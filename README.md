# P48 | Governed Data Lifecycle

## Run with Docker Compose (primary path)

```bash
cp .env.example .env            # then set real random values; .env stays local and is never committed
#   P48_API_KEY, P48_GOVERNANCE_KEY and POSTGRES_PASSWORD: openssl rand -hex 32
docker compose up --build -d
curl http://127.0.0.1:5248/health/ready     # via the nginx proxy: {"status":"ready"}
```

Open **http://127.0.0.1:5248**, connect with `P48_GOVERNANCE_KEY` (or `P48_API_KEY` for read and ingest only), and use the left menu. Swagger is at `/docs` through the UI and at http://127.0.0.1:8248/docs directly. The raw spec is at `/openapi.json`.

> **Status:** Docker Compose was **not run**. The Docker engine did not respond when checked (`docker info` timed out), so it was not restarted. The compose file and Dockerfiles are written but unverified. Everything below was verified natively: a Postgres 18 cluster with pgvector installed, the API on 127.0.0.1:8248, and the Vite UI on 127.0.0.1:5248.

### Screenshots

| Lifecycle console (retained, lineage) | Held: legal hold blocks disposal |
|---|---|
| ![Lifecycle console](docs/screenshots/lifecycle-retained.png) | ![Held dataset](docs/screenshots/lifecycle-held.png) |

| Retention and holds | Retention sweep |
|---|---|
| ![Retention and holds](docs/screenshots/retention-holds.png) | ![Retention sweep](docs/screenshots/retention-sweep.png) |

| Disposal certificate and audit chain | Knowledge base |
|---|---|
| ![Disposal certificate](docs/screenshots/disposal-certificate.png) | ![Knowledge base](docs/screenshots/knowledge-base.png) |

| Check My Understanding | API Explorer |
|---|---|
| ![Check My Understanding](docs/screenshots/understanding.png) | ![API Explorer](docs/screenshots/api-explorer.png) |

## What the project does

A dataset moves through **ingested → classified → retained → held or disposed**.

1. **Ingest.** Items arrive with a content hash. Nothing is visible without a label.
2. **Classify.** Deterministic rules assign `public`, `internal`, `confidential` or `restricted` and name the rule that matched (Luhn-valid card, national ID pattern, email, phone, internal keyword). A source-declared label can raise a label but never lower it. The dataset takes the highest item label.
3. **Retain.** A versioned schedule per label sets a maximum period. The dataset keeps the shortest period among its labels. The end date is inclusive.
4. **Hold or dispose.** A legal hold freezes one dataset. The disposal gate checks disposed, then hold, then retention, and refuses with 409 or 423 without deleting anything. Disposal deletes derived artifacts, then lineage edges, then source items, recounts residue in every store, and rolls back if anything remains. It then writes a disposal certificate with a receipt hash.
5. **Lineage.** Every item has an `ingested` edge from its source. Every redacted excerpt and the dataset digest has `derived` edges from its items. A completeness check runs before each write commits.
6. **Audit.** Every stage, refusal, hold, sweep and disposal goes to a per-tenant SHA-256 hash chain.

Tenant comes from the API key. Governance actions (holds, schedules, sweeps, disposal, audit) need the governance key.

## Timeouts, retries and unknown outcomes

Every external call (storage reads and writes, lineage and certificate writes) runs under a deadline. Reads retry on timeout. Keyed writes (`Idempotency-Key`) retry with the same key, so a retry cannot apply the change twice. Unkeyed writes never retry. When a write's outcome cannot be confirmed, the API does not say success or failure. It returns:

```http
HTTP/1.1 202 Accepted
{"status":"unknown_outcome","operation":"dataset.ingest","operation_id":"…","operation_key":"ingest-42",
 "attempts":3,"reconcile":"/api/v1/operations/…/reconcile","message":"The outcome is unknown. …","request_id":"…"}
```

The UI shows this as an amber **Outcome unknown** banner with a *Reconcile now* button, and lists every retried or unresolved operation in the **Operations** panel. `POST /api/v1/operations/{operation_id}/reconcile` checks whether the change was applied under its key and records `applied`, `not_applied` (only after `RECONCILE_GRACE_S`) or `needs_manual_review`. Reads that time out return `504 DEPENDENCY_TIMEOUT` and change nothing.

Tunables (defaults in brackets; they take effect after `compose.yaml` passes them to the API): `DEADLINE_READ_S` [2], `DEADLINE_WRITE_S` [5], `RETRY_MAX_ATTEMPTS` [3, 1 disables retries], `RETRY_BACKOFF_BASE_S` [0.05], `RETRY_BACKOFF_CAP_S` [1.0], `RECONCILE_GRACE_S` [10]. Details, the operation policy table and the limits are in [docs/architecture.md](docs/architecture.md#timeouts-retries-and-unknown-outcomes).

## Architecture

See [docs/architecture.md](docs/architecture.md) and [docs/adr/0001-deterministic-rules-and-disposal-order.md](docs/adr/0001-deterministic-rules-and-disposal-order.md).

```text
UI (nginx) → /api → FastAPI → service (one transaction per operation)
   → lifecycle stages (ingested, classified, retained, held, disposed)
   → governance rules (one file each) → PostgreSQL 16
```

Layout: `backend/app/lifecycle/` (one file per stage), `backend/app/governance/` (one file per rule), `backend/app/resilience/` (one file per concern: policy, deadline, backoff, retry, outcome, ledger, guard), `frontend/src/` (console, Knowledge Base, quiz, operations panel), `api/openapi.json`, `deploy/`, `docs/`.

## Local run without Docker

Requires Python 3.11+, Node 22+, and PostgreSQL 16+.

```bash
cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[test]'
export DATABASE_URL=postgresql+asyncpg://p48:<password>@127.0.0.1:55472/p48
export AUTH_KEYS='{"<32+ char engineer key>":{"tenant_id":"learning-lab","caller_id":"me","role":"engineer"},"<32+ char governance key>":{"tenant_id":"learning-lab","caller_id":"officer","role":"governance"}}'
export ALLOW_SIMULATED_CLOCK=true
uvicorn app.main:app --host 127.0.0.1 --port 8248

cd ../frontend && npm ci && npm run dev     # UI on http://127.0.0.1:5248, proxies /api to 8248
```

## Test

```bash
# Backend: unit rules, lifecycle database tests (residue, holds, retention, lineage, audit), HTTP contract tests
cd backend && TEST_DATABASE_URL=postgresql+asyncpg://p48:<password>@127.0.0.1:55472/p48_test python -m pytest -q

# Frontend: type check, unit tests and production build
cd frontend && node node_modules/typescript/bin/tsc --noEmit && node node_modules/vitest/vitest.mjs run && node node_modules/vite/bin/vite.js build

# End-to-end (needs the running stack and P48_GOVERNANCE_KEY); also writes the screenshots
cd frontend && P48_GOVERNANCE_KEY=<key> node node_modules/@playwright/test/cli.js test

# Compose test profile
docker compose --profile test run --rm tests
```

The database tests truncate `p48_test`. Never point `TEST_DATABASE_URL` at real data. Acceptance criteria and their tests are mapped in [docs/verification.md](docs/verification.md).

## Security notes

- **Secrets:** keys and the database password come from the environment. `.env` is gitignored and holds only local values.
- **Authentication:** `X-API-Key` is compared in constant time and maps to tenant, caller and role.
- **Authorization:** governance actions need the `governance` role (`403 GOVERNANCE_ROLE_REQUIRED` otherwise).
- **Tenant binding:** request bodies reject `tenant_id` and `role` (422). Other tenants get 404.
- **Untrusted content:** item text is stored as data. Responses return a redacted excerpt, never the full text, and error messages never echo content.
- **Refusals are evidence:** blocked disposals and refused holds are written to the audit chain.
- **Simulated clock:** `ALLOW_SIMULATED_CLOCK` is a lab switch. It is recorded on every decision. Keep it `false` in production.
- **Threat model (summary):** spoofing (keys), tampering (hash chain, receipt hash, residue recount), repudiation (audit with actor), information disclosure (redacted excerpts, pseudonymous dataset reference in certificates), denial of service (input limits: 50 items, 2000 characters each), elevation of privilege (role gate at each governance endpoint).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `AUTHENTICATION_REQUIRED` | Wrong or missing key. Check `.env` and reconnect in the UI. |
| `GOVERNANCE_ROLE_REQUIRED` | An engineer key was used for a hold, schedule, sweep or disposal. Use the governance key. |
| `LEGAL_HOLD_ACTIVE` (423) | The dataset is held. Release the hold first; nothing has been deleted. |
| `RETENTION_NOT_EXPIRED` (423) | The retention end has not passed at the evaluated date. Wait, or use a simulated date with `ALLOW_SIMULATED_CLOCK=true`. |
| `SIMULATED_CLOCK_DISABLED` (422) | An `as_of` date was sent but the lab clock is off. Set `ALLOW_SIMULATED_CLOCK=true` or omit `as_of`. |
| `IDEMPOTENCY_CONFLICT` (409) | The same `Idempotency-Key` was reused with a different payload. Use a new key. |
| `DISPOSAL_INCOMPLETE` (500) | Residue remained after the deletes. The disposal was rolled back. Investigate the store before retrying. |
| `LINEAGE_INCOMPLETE` (500) | A write would have left an untraceable node. The ingest was rolled back. |
| Verify shows `valid: false` | Either the stored certificate was edited (`hash_matches: false`) or rows reappeared (`residue_zero: false`). Investigate before trusting it. |
| `/health/ready` returns 503 | The database is unreachable. Check `DATABASE_URL`. |
| `202` with `unknown_outcome` | A write timed out after it may have applied. Nothing is reported as done or failed. Click **Reconcile now** or call `POST /api/v1/operations/{operation_id}/reconcile`. Do not resend with a new key. |
| `RECONCILE_TOO_EARLY` (409) | The write has no visible effect yet, but the grace window has not passed. Reconcile again after `RECONCILE_GRACE_S`. |
| `DEPENDENCY_TIMEOUT` (504) | A read did not finish within `DEADLINE_READ_S` after all retries. Nothing changed. Retry later, or raise the deadline if the database is slow. |
| `DEPENDENCY_UNAVAILABLE` (503) | A read hit a database connection error after all retries. Nothing changed. |
| `OPERATION_NOT_FOUND` (404) | The operation id is not in this tenant. |

## Known limitations and deferred controls

- Docker Compose was not run (Docker engine unresponsive). Live Azure was not verified and no Azure OpenAI call is made: classification is deterministic and needs no model.
- Timeouts, bounded retries and unknown-outcome handling are implemented for every external call (see the section above). Faults are tested in-process by injecting slow or lost-reply steps. Network partitions, a database that stops mid-commit and clock skew are not tested. There is no circuit breaker.
- Retention sweeps run on demand (`POST /api/v1/retention/sweep`), not on a schedule.
- Classification is pattern-based. It is not a semantic or ML classifier, so it can miss sensitive text that matches no rule.
- Concurrent creation with the same idempotency key can hit the unique constraint and return 500 instead of 409. No retry is implemented.
- The audit hash chain is tamper-evident inside the database. A superuser can rewrite the chain. External anchoring is deferred.
- Dataset names and purposes are cleared at disposal, but the source name stays in the certificate.
- No backup, encryption-at-rest policy, key rotation, rate limiting, or load-test results are included.
- Azure Bicep is a template only and was not deployed. See [deploy/azure/README.md](deploy/azure/README.md).

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p48
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
