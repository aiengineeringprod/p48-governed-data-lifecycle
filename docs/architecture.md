# P48 architecture

```text
Browser → nginx (UI, /api proxy) → FastAPI (auth, routes, error envelope)
  → LifecycleService (one DB transaction per operation; refusals audited before raising)
      → lifecycle/ingested → classified → lineage → retained        (create)
      → lifecycle/held                                               (hold, release)
      → disposal gate (governance/disposal_gate) → lifecycle/disposed (dispose, sweep)
      → lifecycle/certificate                                        (receipt hash, verify)
  → resilience (one file per concern): policy, deadline, backoff, retry, outcome, ledger, guard
  → governance rules: classification_rules, redaction, retention_schedule, legal_hold,
    disposal_gate, residue_check, lineage_completeness, audit_chain
  → PostgreSQL 16: datasets, data_items, derived_artifacts, lineage_edges, legal_holds,
    retention_schedule_versions, disposal_certificates, audit_events, external_operations
```

## Lifecycle state

The stage shown in the UI is computed from stored facts, not stored as a column:

| Facts | Stage |
|---|---|
| status `disposed` | disposed |
| active legal hold | held |
| `retain_until` set | retained |
| `label` set | classified |
| otherwise | ingested |

## Disposal sequence

1. Lock the dataset row (`SELECT ... FOR UPDATE`) so a hold placed concurrently is seen.
2. Evaluate the gate: disposed, then hold, then retention at the evaluated date. A refusal is audited and returned.
3. Delete derived artifacts, lineage edges, then items.
4. Recount residue for the dataset id in all three content tables. Any non-zero count raises, rolling the transaction back.
5. Tombstone the dataset (name and purpose cleared, item count zero, stage log entry).
6. Build the certificate payload (counts, label counts before deletion, residue after, policy version, clock) and its SHA-256 receipt hash. Append an audit event.

Verification recomputes the receipt hash from the stored payload and recounts residue now.

## Data classes

| Table | Holds content | Removed at disposal |
|---|---|---|
| data_items | yes (raw text) | yes |
| derived_artifacts | yes (redacted excerpts and digest) | yes |
| lineage_edges | no (ids only) | yes |
| datasets | name and purpose | cleared to `disposed` |
| legal_holds, retention_schedule_versions, audit_events, disposal_certificates | no | kept as evidence |

## Timeouts, retries and unknown outcomes

Every external call the service makes goes through `OperationGuard.run` (`resilience/guard.py`). The guard applies a deadline, bounded retries and, when a write cannot be confirmed, an explicit `unknown_outcome`.

### External calls and their policy

| Operation (`policy.py`) | Calls | Deadline | Attempts | Retried on timeout | Effect on timeout |
|---|---|---|---|---|---|
| `storage.read` | list, get, lineage, holds, schedules, certificates, verify, audit | `DEADLINE_READ_S` (2 s) | `RETRY_MAX_ATTEMPTS` (3) | yes, same request | none: `504 DEPENDENCY_TIMEOUT` |
| `dataset.ingest` | `POST /datasets` (keyed by Idempotency-Key) | `DEADLINE_WRITE_S` (5 s) | 3 | yes, same key | `202 unknown_outcome` after the last attempt |
| `certificate.generate` | `POST .../dispose`, and each item of a sweep (keyed) | `DEADLINE_WRITE_S` | 3 | yes, same key | `202 unknown_outcome` (sweep item: `unknown_outcome`) |
| `legal_hold.place`, `legal_hold.release`, `retention_schedule.publish` | unkeyed writes | `DEADLINE_WRITE_S` | 1 | never | `202 unknown_outcome` at once |

- **Model and adapter calls.** The project makes none. Classification is deterministic (ADR 0001), so there is no provider adapter to guard. If one is added, it must be registered as a new `OperationPolicy`.
- **Lineage writes.** Lineage edges and derived artifacts are written in the same transaction as their ingest or disposal. They have no separate call that can fail alone, so they share that operation's deadline, retries and outcome. A failed lineage check still rolls the whole ingest back.
- **Certificate generation.** Happens inside the disposal transaction, so it is the `certificate.generate` operation.

### Deadlines

`run_with_deadline` wraps each attempt in `asyncio.timeout`. When the deadline fires, the attempt is cancelled and raises `OperationTimeout`, a `TimeoutError`. The database session rolls back on cancellation, so a timeout before commit leaves nothing behind. A timeout during commit is the case that needs the unknown-outcome path.

### Retries and backoff

- Only `OperationTimeout` and SQLAlchemy `OperationalError` are retried. Business refusals (`DomainError`: 409, 423 and so on) are never retried.
- A retry happens only when the operation is idempotent. A keyed write replays the same key, so the server returns the stored result instead of applying the change again. The tests show that the audit event, dataset row and certificate are each written once.
- Delay before retry *n* is uniform in `[0, min(cap, base * 2^(n-1))]` (full jitter). Defaults: base 0.05 s, cap 1.0 s. The exponent is clamped, so very large attempt counts cannot overflow.
- Every failed attempt is listed on the operation with its error type and backoff. Each retry increments `p48_operation_retries`. A keyed write that succeeds after retries is recorded as `completed`.

### Unknown outcome

A write whose attempts are all exhausted, or whose unkeyed attempt times out, may or may not have taken effect. The guard then:

1. Writes an `external_operations` row with state `unknown_outcome`, its operation key, resource and attempt list. The row and an `operation.unknown_outcome` audit event commit together. If the ledger write fails, the response still carries the operation id and key, and the failure is logged.
2. Raises `UnknownOutcome`. The API returns **202** with `{status: "unknown_outcome", operation, operation_id, operation_key, attempts, reconcile, message}`. This is not an error envelope, and no field says success or failure.
3. The UI shows an amber "Outcome unknown" banner and the Operations panel. Neither shows green or red.

Reconciliation (`POST /api/v1/operations/{operation_id}/reconcile`) resolves the row:

| Operation | Check under the operation key | Result |
|---|---|---|
| `dataset.ingest` | a dataset with that Idempotency-Key exists | `applied`, with the dataset id as `reference` |
| `certificate.generate` | a certificate with that Idempotency-Key exists | `applied`, with the certificate id |
| either, nothing found | none | `not_applied`, but only after `RECONCILE_GRACE_S` (10 s). Earlier: `409 RECONCILE_TOO_EARLY` |
| unkeyed write | cannot be checked by key | `needs_manual_review` |

Resolved rows are returned unchanged on later calls. Reconciliation writes an audit event. Resending the write with the same Idempotency-Key is also safe for keyed writes.

State machine for an operation row:

```text
completed                         (succeeded, possibly after retries)
unknown_outcome --reconcile--> applied | not_applied | needs_manual_review
```

### Limits

- The grace window is a heuristic. A server-side commit can outlast the client deadline. The grace window gives an in-flight commit time to land before `not_applied` is concluded. It is not a fence.
- Faults are injected in-process (a coroutine that applies and then hangs). Network partitions, a DB that stops responding mid-commit, and clock skew are not tested.
- Ledger and retry state live in PostgreSQL. A circuit breaker is not implemented.

## Observability

- Metrics: `/metrics` (governance only), `p48_stage_transitions`, `p48_policy_denials`, `p48_audit_events`, `p48_operation_retries{operation}`, `p48_operation_outcomes{operation,outcome}` (`completed` counts only writes that succeeded after at least one retry; also `timeout` and `unknown_outcome`).
- Traces: spans `lifecycle.ingest_classify_retain` and `lifecycle.dispose`. They are exported when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
- Logs carry the request id and error code, never item content.
