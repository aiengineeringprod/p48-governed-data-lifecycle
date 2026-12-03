"""Timeouts, retries and unknown outcomes against the real database and HTTP app.

Each test injects a fault into one lifecycle step: a write that applies and then loses its reply,
a write that never applies, or a read that hangs. Deadlines are short so the tests stay fast. Setup steps that are not under test use the default service, so a slow setup cannot trip a fault test's deadline.
"""

import asyncio
import dataclasses
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.contracts import DisposeIn, DomainError, HoldIn, SweepIn
from app.main import create_app
from app.resilience.outcome import UnknownOutcome
from app.service import LifecycleService

from .conftest import (
    ENGINEER,
    FAR_FUTURE,
    GOVERNANCE,
    KEY_ENGINEER,
    KEY_GOVERNANCE,
    SAMPLE_DATASET,
    count_rows,
    dataset_body,
    headers,
    make_settings,
    now,
)

pytestmark = pytest.mark.db
HANG = 5  # seconds; far beyond the 0.5s deadlines used here


def tight(**overrides):
    base = dataclasses.replace(
        make_settings(),
        deadline_read_s=0.5,
        deadline_write_s=0.5,
        retry_max_attempts=3,
        retry_backoff_base_s=0.001,
        retry_backoff_cap_s=0.002,
        reconcile_grace_s=0.0,
    )
    return dataclasses.replace(base, **overrides)


@pytest_asyncio.fixture
async def tight_service(db):
    return LifecycleService(db, tight())


@pytest_asyncio.fixture
async def tight_client(db):  # depends on db so the tables are truncated for each test
    app = create_app(tight())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


async def count_events(db, event_type: str) -> int:
    async with db.engine.connect() as connection:
        result = await connection.execute(
            text("SELECT count(*) FROM audit_events WHERE event_type = :t"), {"t": event_type}
        )
        return int(result.scalar_one())


async def ledger_rows(db, state: str | None = None) -> list[dict]:
    sql = "SELECT id, operation, operation_key, state, attempts, reference FROM external_operations"
    params: dict = {}
    if state:
        sql += " WHERE state = :state"
        params["state"] = state
    async with db.engine.connect() as connection:
        rows = (await connection.execute(text(sql), params)).mappings().all()
        return [dict(row) for row in rows]


def applied_then_reply_lost(original):
    """The write commits, then the caller never hears back before its deadline."""

    async def wrapped(self, *args, **kwargs):
        result = await original(self, *args, **kwargs)
        await asyncio.sleep(HANG)
        return result

    return wrapped


def never_applied(original):
    """The request hangs before the write starts, so nothing is committed."""

    async def wrapped(self, *args, **kwargs):
        await asyncio.sleep(HANG)
        return await original(self, *args, **kwargs)

    return wrapped


# ---------- ingest ----------


async def test_ingest_that_applied_but_timed_out_is_unknown_not_success(
    db, tight_client, monkeypatch
):
    monkeypatch.setattr(
        LifecycleService,
        "_create_dataset_tx",
        applied_then_reply_lost(LifecycleService._create_dataset_tx),
    )
    response = await tight_client.post(
        "/api/v1/datasets",
        json=SAMPLE_DATASET,
        headers=headers(KEY_ENGINEER, "ingest-unknown-1"),
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "unknown_outcome"
    assert body["operation_key"] == "ingest-unknown-1" and body["operation"] == "dataset.ingest"
    for success_field in ("id", "item_count", "stage", "label", "certificate_id"):
        assert success_field not in body, "an unknown outcome must not carry success fields"
    assert body["attempts"] == 3, "the keyed write was retried up to the bound first"
    assert body["reconcile"] == f"/api/v1/operations/{body['operation_id']}/reconcile"

    listed = (await tight_client.get("/api/v1/operations", headers=headers(KEY_ENGINEER))).json()
    assert [op["state"] for op in listed] == ["unknown_outcome"]
    assert listed[0]["reconcilable"] is True and len(listed[0]["attempts"]) == 3

    reconciled = await tight_client.post(
        f"/api/v1/operations/{body['operation_id']}/reconcile", headers=headers(KEY_ENGINEER)
    )
    assert reconciled.status_code == 200
    resolved = reconciled.json()
    assert resolved["state"] == "applied" and resolved["reconcilable"] is False
    datasets = (await tight_client.get("/api/v1/datasets", headers=headers(KEY_ENGINEER))).json()
    assert [d["id"] for d in datasets] == [resolved["reference"]]


async def test_ingest_that_never_applied_reconciles_to_not_applied_after_grace(db, monkeypatch):
    monkeypatch.setattr(
        LifecycleService, "_create_dataset_tx", never_applied(LifecycleService._create_dataset_tx)
    )
    slow_grace = LifecycleService(db, tight(retry_max_attempts=1, reconcile_grace_s=3600))
    with pytest.raises(UnknownOutcome) as raised:
        await slow_grace.create_dataset(ENGINEER, dataset_body(), "never-1", now())
    operation_id = raised.value.operation_id

    with pytest.raises(DomainError) as too_early:
        await slow_grace.reconcile_operation(ENGINEER, operation_id, now())
    assert too_early.value.code == "RECONCILE_TOO_EARLY"

    fast_grace = LifecycleService(db, tight(retry_max_attempts=1, reconcile_grace_s=0))
    resolved = await fast_grace.reconcile_operation(ENGINEER, operation_id, now())
    assert resolved.state == "not_applied" and resolved.reference is None
    assert await count_rows(db, "datasets") == 0, "nothing was written, and nothing is claimed"


async def test_an_idempotent_ingest_retry_does_not_double_apply(db, tight_service, monkeypatch):
    original = LifecycleService._create_dataset_tx
    attempts = 0

    async def first_attempt_loses_reply(self, *args, **kwargs):
        nonlocal attempts
        attempts += 1
        result = await original(self, *args, **kwargs)
        if attempts == 1:
            await asyncio.sleep(HANG)
        return result

    monkeypatch.setattr(LifecycleService, "_create_dataset_tx", first_attempt_loses_reply)
    detail, created = await tight_service.create_dataset(
        ENGINEER, dataset_body(), "dup-ingest-1", now()
    )
    assert attempts == 2 and created is False, "the retry replays the keyed result"
    assert await count_rows(db, "datasets") == 1
    assert await count_events(db, "dataset.ingested") == 1
    completed = await ledger_rows(db, "completed")
    assert len(completed) == 1 and len(completed[0]["attempts"]) == 1
    assert completed[0]["attempts"][0]["error"] == "OperationTimeout"
    assert detail.item_count == 3


# ---------- disposal and sweep ----------


async def test_a_disposal_retry_does_not_double_apply_the_certificate(
    db, service, tight_service, monkeypatch
):
    detail, _ = await service.create_dataset(ENGINEER, dataset_body(), "ing-d", now())
    original = LifecycleService._dispose_transaction
    attempts = 0

    async def first_attempt_loses_reply(self, *args, **kwargs):
        nonlocal attempts
        attempts += 1
        result = await original(self, *args, **kwargs)
        if attempts == 1:
            await asyncio.sleep(HANG)
        return result

    monkeypatch.setattr(LifecycleService, "_dispose_transaction", first_attempt_loses_reply)
    out, created = await tight_service.dispose(
        GOVERNANCE, detail.id, "dispose-retry-1", DisposeIn(as_of=FAR_FUTURE), now()
    )
    assert attempts == 2 and created is False
    assert await count_rows(db, "disposal_certificates") == 1
    assert await count_events(db, "dataset.disposed") == 1
    assert out.dataset.status == "disposed"


async def test_a_sweep_reports_an_unknown_item_as_unknown_and_applies_it_once(
    db, service, tight_service, monkeypatch
):
    await service.create_dataset(ENGINEER, dataset_body(), "ing-sweep", now())
    monkeypatch.setattr(
        LifecycleService,
        "_dispose_transaction",
        applied_then_reply_lost(LifecycleService._dispose_transaction),
    )
    result = await tight_service.sweep(GOVERNANCE, SweepIn(as_of=FAR_FUTURE), now())
    assert result.unknown_outcome == 1 and result.disposed == 0 and result.skipped == 0
    assert [item.outcome for item in result.results] == ["unknown_outcome"]
    assert "Reconcile operation" in result.results[0].reason
    assert await count_rows(db, "disposal_certificates") == 1, "the retries did not dispose twice"


# ---------- unkeyed writes and reads ----------


async def test_an_unkeyed_write_is_never_retried_and_its_timeout_is_unknown(
    db, service, tight_service, monkeypatch
):
    detail, _ = await service.create_dataset(ENGINEER, dataset_body(), "ing-hold", now())
    calls = 0
    original = LifecycleService._active_hold

    async def slow_hold_check(self, session, tenant_id, dataset_id):
        nonlocal calls
        calls += 1
        await asyncio.sleep(HANG)
        return await original(self, session, tenant_id, dataset_id)

    monkeypatch.setattr(LifecycleService, "_active_hold", slow_hold_check)
    with pytest.raises(UnknownOutcome) as raised:
        await tight_service.place_hold(
            GOVERNANCE, HoldIn(dataset_id=detail.id, reason="litigation hold"), now()
        )
    assert calls == 1, "an unkeyed write gets exactly one attempt"
    rows = await ledger_rows(db, "unknown_outcome")
    assert rows[0]["operation"] == "legal_hold.place" and rows[0]["id"] == raised.value.operation_id


async def test_a_hanging_read_times_out_with_bounded_retries_and_no_unknown_record(
    db, service, tight_client, monkeypatch
):
    detail, _ = await service.create_dataset(ENGINEER, dataset_body(), "ing-read", now())
    dataset_id = detail.id
    calls = 0
    original = LifecycleService._detail

    async def slow_detail(self, session, dataset):
        nonlocal calls
        calls += 1
        await asyncio.sleep(HANG)
        return await original(self, session, dataset)

    monkeypatch.setattr(LifecycleService, "_detail", slow_detail)
    response = await tight_client.get(
        f"/api/v1/datasets/{dataset_id}", headers=headers(KEY_ENGINEER)
    )
    assert response.status_code == 504
    body = response.json()
    assert body["error"]["code"] == "DEPENDENCY_TIMEOUT"
    assert body["error"]["category"] == "dependency_timeout"
    assert calls == 3, "reads are retried up to the bound"
    assert await ledger_rows(db) == [], "a read has no side effect, so nothing is recorded"


# ---------- contract ----------


async def test_openapi_and_taxonomy_document_the_unknown_outcome_contract(tight_client):
    spec = (await tight_client.get("/openapi.json")).json()
    assert "/api/v1/operations/{operation_id}/reconcile" in spec["paths"]
    assert "/api/v1/operations" in spec["paths"]
    assert "202" in spec["paths"]["/api/v1/datasets"]["post"]["responses"]
    assert "504" in spec["paths"]["/api/v1/datasets/{dataset_id}"]["get"]["responses"]
    taxonomy = (await tight_client.get("/api/v1/taxonomy", headers=headers(KEY_ENGINEER))).json()
    categories = {entry["category"]: entry for entry in taxonomy}
    assert categories["unknown_outcome"]["http_status"] == 202
    assert categories["dependency_timeout"]["http_status"] == 504
    assert categories["dependency_timeout"]["retryable"] is True
    assert categories["unknown_outcome"]["retryable"] is False


async def test_reconcile_of_an_unknown_id_is_not_found(tight_client):
    response = await tight_client.post(
        f"/api/v1/operations/{uuid4()}/reconcile", headers=headers(KEY_GOVERNANCE)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "OPERATION_NOT_FOUND"
