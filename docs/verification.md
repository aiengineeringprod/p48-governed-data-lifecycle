# P48 verification

## Current fixture/container release (2026-12-06)

The [source-matched release report](../../../quality/ci-checks/p48-browser-release/results.json)
records **93 backend, 27 frontend and 2 browser tests passing, with zero skips**.
Image builds, fresh PostgreSQL/pgvector runtime readiness, UI-proxied OpenAPI
(22 paths), Swagger and owned cleanup passed. The 8 README-linked screenshots
were captured through the running container UI; publication checks byte-compare
them with the release captures.

Run from this project directory after installing frontend dependencies and Chromium:

```bash
python3 .github/scripts/compose_ci.py --project-id p48 --browser
```

CI supplies random temporary credentials from `.env.example`, not `.env`, and
requires a governance principal in the learning tenant. The browser ingests a
dataset, checks retained lineage and retention refusal, places/releases a legal
hold, runs a simulated-clock sweep and requires a disposed result for that exact
dataset. Certificate verification requires a matching hash and nonempty,
all-zero residue counts; the audit chain must verify. Source code/API content,
Knowledge Base navigation, quiz grading with at least seven questions and
mobile controls within a one-pixel overflow allowance also pass.

The six Knowledge Base labels previously used five positional icons, preventing
the initial render. Named icons fix the mismatch, with a disconnected-render
component regression. Initial attempts exposed invalid Testing Library options
and a missing per-file jsdom directive in that regression; both were corrected.
Failed attempt reports/logs remain alongside the final report. Exact Compose
namespace checks confirm no owned containers or volumes remain.

This is a source-fingerprinted working-tree fixture run, **not** clean-checkout
reproduction, hosted Actions, live Azure, network-fault acceptance or independent
production certification. Existing databases and volumes were not migrated.
The simulated sweep is not evidence of a production scheduler, backup deletion
or externally anchored audit retention. Remaining integration limits below
still apply.

## Historical native report

Everything below describes the earlier native verification, not the current
container release. Its Docker-unavailable statements are historical.

## What was run

| Check | Result | Notes |
|---|---|---|
| Backend `pytest` (native PostgreSQL 18 on a scratch port, database `p48_test`) | **93 passed, 0 failed** | 67 existing (unit rules, lifecycle DB, HTTP contract) + 17 new unit (`test_unit_deadline_backoff.py`, `test_unit_retry_guard.py`) + 9 new DB and HTTP (`test_resilience_db.py`) |
| Backend `ruff check` and `ruff format --check` | clean | Line length relaxed for prose lines (E501 ignored) |
| Frontend `tsc --noEmit` | pass | Includes the new operations panel, banner and types |
| Frontend Vitest | **26 passed, 0 failed** in 6 files | Adds `operation-logic.test.ts` (202 mapping, reconcile rule) and `OperationsPanel.test.tsx` (unknown state visual and reconcile action). Run from a colon-free mirror copy in scratch, because the workspace path contains `:` and breaks Vitest's jsdom suites |
| Frontend `npm run build` | pass | Also run in the mirror |
| Docker Compose | **not run** | Deliberately not started: another process was running compose sweeps against this project. `compose.yaml` was checked only by parsing it as YAML, and it now passes the new deadline and retry variables to the API |
| Playwright end-to-end (`node` directly, not `npx`) | **1 passed in an earlier run; not re-run after the operations panel was added** | Ingest, hold, release, sweep, certificate verify, chain verify, knowledge base, quiz, API Explorer. Writes 8 screenshots |
| Live OpenAPI export | `api/openapi.json` | 22 paths, 25 operations (adds `GET /api/v1/operations` and `POST /api/v1/operations/{operation_id}/reconcile`). Generated from `create_app().openapi()` in scratch |
| Live Azure | **not verified** | Fixture mode only; the lifecycle makes no model call |

## Acceptance criteria (PRD section 12)

| Criterion | Status | Evidence |
|---|---|---|
| Setup and execution work from a clean checkout using documented commands | Partly | Native run verified. Compose path written but not run (Docker unresponsive) |
| API contracts and configuration are versioned | Met | `CONTRACT_VERSION = p48.v1`, `POLICY_VERSION = p48.disposal-gate.v1`, retention schedule versions, `api/openapi.json`. Test: `test_openapi_documents_every_operation_with_summaries_and_tags`, `test_schedule_versions_and_rules_are_listed` |
| At least 10 positive, negative and boundary tests | Met | See the list below (more than 40 behavioural tests) |
| Authorization and tenant isolation tests pass | Met | `test_engineer_cannot_hold_dispose_sweep_or_publish_schedules`, `test_another_tenant_gets_not_found_for_a_dataset`, `test_tenant_b_cannot_see_or_dispose_tenant_a_datasets`, `test_requests_without_a_valid_key_are_rejected_with_the_error_envelope`, `test_missing_idempotency_key_and_extra_body_fields_fail_validation` |
| Timeout, retry and unknown-outcome behaviour is demonstrated | **Met (in-process)** | Deadlines, bounded jittered retries, and `unknown_outcome` with reconciliation. Tests: `test_resilience_db.py` (ingest applied-then-lost, ingest never applied, retried ingest and disposal do not double-apply, sweep unknown item, unkeyed hold not retried, read timeout 504), `test_unit_deadline_backoff.py`, `test_unit_retry_guard.py`. Network-level faults are not injected (see Not verified) |
| Traces and operational metrics are queryable | Met (metrics) / partly (traces) | `/metrics` returns `p48_stage_transitions`, `p48_policy_denials`, `p48_audit_events`. Spans are created for ingest and disposal; they are exported only when an OTLP endpoint is set, which was not run |
| README includes architecture, local run, test, security and troubleshooting | Met | README.md |
| Known limitations and deferred production controls are documented | Met | README.md, ADR 0001 |

## Custom requirements

| Requirement | Test(s) |
|---|---|
| Classify data (sensitivity labels) | `test_unit_classification.py` (card, email, phone, national ID, keyword, default, highest label, declared-label rules, card length boundaries) |
| Retention and disposal schedules | `test_unit_rules.py::test_default_schedule_keeps_restricted_shortest_for_minimisation`, `test_dataset_retention_is_the_shortest_period_among_its_labels`, `test_retention_boundary_is_inclusive_on_the_end_instant`; `test_lifecycle_db.py::test_new_schedule_applies_to_new_datasets_only`, `test_schedule_missing_a_label_is_refused` |
| Legal holds block disposal | `test_lifecycle_db.py::test_legal_hold_blocks_disposal_and_is_recorded`, `test_sweep_skips_held_datasets_and_disposes_the_rest`, `test_second_active_hold_and_hold_on_disposed_dataset_are_refused`; `test_api.py::test_hold_then_dispose_is_blocked_with_423_and_nothing_is_deleted` |
| Releasing a hold deletes nothing | `test_releasing_a_hold_deletes_nothing_and_allows_later_disposal` |
| **Disposal leaves no residual rows** | `test_lifecycle_db.py::test_disposal_leaves_no_residual_rows_and_no_content`, `test_disposal_before_retention_end_is_refused_without_deleting` |
| Disposal certificate with verification | `test_certificate_verifies_and_detects_tampering`; `test_api.py::test_disposal_returns_a_certificate_then_replays_with_200` |
| Lineage from source to derived artifact, complete | `test_ingest_runs_every_stage_and_leaves_complete_lineage`; `test_unit_rules.py::test_lineage_*` (missing ingest edge, orphan artifact, derivation from non-item, item without artifact); `test_api.py::test_lineage_endpoint_reports_completeness` |
| Derived copies never hold raw identifiers | `test_derived_copies_never_contain_raw_identifiers`; `test_unit_classification.py::test_redact_*` |
| Declared labels cannot lower the label | `test_declared_label_cannot_lower_a_card_number` |
| Idempotency and conflicts | `test_replayed_key_returns_the_same_dataset_and_a_new_payload_conflicts`, `test_disposal_is_idempotent_on_replay_and_refuses_a_different_key`, `test_same_key_with_a_different_payload_is_a_conflict` |
| Audit chain verifies after the lifecycle | `test_audit_chain_verifies_after_the_full_lifecycle`; `test_sweep_and_audit_endpoints_report_chain_validity` |
| Contracts forbid tenant identity in bodies | `test_contracts_forbid_tenant_identity_in_the_body`, `test_api.py::test_missing_idempotency_key_and_extra_body_fields_fail_validation` |
| Frontend quiz: 4 tracks, 7 questions each | `Quiz.test.tsx` |
| Frontend lifecycle state logic | `lifecycle-logic.test.ts`, `LifecycleTrack.test.tsx`, `format.test.ts` |
| Timeout fires at the deadline and cancels the call | `test_unit_deadline_backoff.py::test_timeout_fires_at_the_deadline` |
| Retries are bounded; backoff is jittered and capped | `test_unit_retry_guard.py::test_retries_are_bounded_and_every_attempt_is_listed`, `test_writes_stop_retrying_at_the_bound_and_then_report_unknown`; `test_unit_deadline_backoff.py::test_every_delay_stays_within_zero_and_the_cap`, `test_delays_are_jittered_not_fixed_and_spread_across_the_window`, `test_very_large_attempt_numbers_do_not_overflow` |
| Idempotent retry does not double-apply | `test_unit_retry_guard.py::test_an_idempotent_retry_does_not_double_apply`; `test_resilience_db.py::test_an_idempotent_ingest_retry_does_not_double_apply`, `test_a_disposal_retry_does_not_double_apply_the_certificate` |
| Unknown outcome is recorded and is not reported as success | `test_unit_retry_guard.py::test_an_unknown_outcome_is_recorded_and_never_reported_as_success`; `test_resilience_db.py::test_ingest_that_applied_but_timed_out_is_unknown_not_success`, `test_ingest_that_never_applied_reconciles_to_not_applied_after_grace`; UI: `OperationsPanel.test.tsx`, `operation-logic.test.ts` |
| Read timeouts are not unknown outcomes | `test_unit_retry_guard.py::test_a_read_timeout_is_a_retryable_dependency_error_and_writes_no_record`; `test_resilience_db.py::test_a_hanging_read_times_out_with_bounded_retries_and_no_unknown_record` |
| Animated lifecycle and lineage UI | Screenshots and `e2e/project.spec.ts` (track classes `stage-retained`, `stage-held`) |

## Not verified (explicit)

- Docker Compose build and run, including the `test` profile.
- Live Azure OpenAI or any cloud deployment (the Bicep template was not deployed).
- Latency, throughput, cost and recovery benchmarks.
- Network-level faults: lost connections, partitions, and a database that stops in the middle of a commit. Faults are injected in-process, by letting a step apply and then hang.
- Clock skew between the client and server, and the grace-window heuristic under real latency.
- Playwright end-to-end run of the unknown-outcome banner. Only the component and unit tests cover it.
- Docker Compose build and run with the new deadline variables.
- OpenTelemetry export to a collector.
- Behaviour under concurrency beyond the single-run tests.
- No model or provider adapter exists, so no adapter timeout or retry was tested. Lineage writes share their enclosing transaction's deadline and are not timed separately.
