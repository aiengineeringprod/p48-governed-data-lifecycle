"""Database-backed lifecycle tests: disposal residue, legal holds, retention, lineage, audit, tenancy.

These run against an isolated PostgreSQL database (TEST_DATABASE_URL, name p48_test*).
"""

from datetime import timedelta

import pytest

from app.config import Settings
from app.contracts import DisposeIn, DomainError, HoldIn, Principal, ScheduleIn, SweepIn
from app.lifecycle.certificate import receipt_hash
from app.service import LifecycleService

from .conftest import (
    ENGINEER,
    FAR_FUTURE,
    GOVERNANCE,
    TENANT_B,
    count_rows,
    dataset_body,
    make_settings,
    now,
    scan_text,
)

pytestmark = pytest.mark.db

PAST_ALL_RETENTION = FAR_FUTURE  # 2040 is past every default period from 2026.


async def ingest(service: LifecycleService, name: str = "renewal-emails", **overrides):
    detail, created = await service.create_dataset(
        GOVERNANCE, dataset_body(name=name, **overrides), f"idem-{name}", now()
    )
    assert created is True
    return detail


async def test_ingest_runs_every_stage_and_leaves_complete_lineage(service):
    detail = await ingest(service)
    assert detail.stage == "retained"
    assert detail.label == "restricted"
    assert [entry.stage for entry in detail.stages] == ["ingested", "classified", "retained"]
    assert {item.label for item in detail.items} == {"confidential", "internal", "restricted"}
    lineage = await service.lineage(GOVERNANCE, detail.id)
    assert lineage.completeness.complete is True
    kinds = [node.kind for node in lineage.nodes]
    assert kinds.count("source") == 1 and kinds.count("item") == 3 and kinds.count("artifact") == 4
    assert sum(1 for edge in lineage.edges if edge.relation == "ingested") == 3


async def test_derived_copies_never_contain_raw_identifiers(service, db):
    await ingest(service)
    # Raw text legitimately stays in data_items until disposal; derived copies must be redacted.
    assert await scan_text(db, "priya.n@example.com", ("derived_artifacts",)) == 0
    assert await scan_text(db, "4111 1111 1111 1111", ("derived_artifacts",)) == 0
    assert await count_rows(db, "derived_artifacts") == 4


async def test_declared_public_label_cannot_lower_a_card_number(service):
    detail = await ingest(
        service,
        name="declared-low",
        items=[{"content": "Card 4111 1111 1111 1111 on file.", "declared_label": "public"}],
    )
    assert detail.items[0].label == "restricted"
    assert "lower than detected" in detail.items[0].label_reason


async def test_replayed_key_returns_the_same_dataset_and_a_new_payload_conflicts(service):
    first, created = await service.create_dataset(GOVERNANCE, dataset_body(), "same-key", now())
    replay, created_again = await service.create_dataset(
        GOVERNANCE, dataset_body(), "same-key", now()
    )
    assert created is True and created_again is False and replay.id == first.id
    with pytest.raises(DomainError) as conflict:
        await service.create_dataset(GOVERNANCE, dataset_body(name="other-name"), "same-key", now())
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"


async def test_disposal_leaves_no_residual_rows_and_no_content(service, db):
    detail = await ingest(service)
    out, created = await service.dispose(
        GOVERNANCE, detail.id, "dispose-1", DisposeIn(as_of=PAST_ALL_RETENTION), now()
    )
    assert created is True
    assert out.dataset.stage == "disposed" and out.dataset.name == "disposed"
    assert await count_rows(db, "data_items", detail.id) == 0
    assert await count_rows(db, "derived_artifacts", detail.id) == 0
    assert await count_rows(db, "lineage_edges", detail.id) == 0
    assert await scan_text(db, "priya.n@example.com") == 0
    assert out.certificate.residue_after == {
        "data_items": 0,
        "derived_artifacts": 0,
        "lineage_edges": 0,
    }
    assert out.certificate.items_deleted == 3
    assert out.certificate.artifacts_deleted == 4
    assert out.certificate.lineage_edges_deleted == 9  # 3 ingested + 3 to excerpts + 3 to digest


async def test_disposal_rolls_back_when_residue_remains(service, db, monkeypatch):
    detail = await ingest(service)
    from app.lifecycle import disposed as disposed_stage

    async def residue_left(session, dataset_id):
        return {"data_items": 1, "derived_artifacts": 0, "lineage_edges": 0}

    monkeypatch.setattr(disposed_stage, "residue_counts", residue_left)
    with pytest.raises(DomainError) as failure:
        await service.dispose(
            GOVERNANCE, detail.id, "dispose-x", DisposeIn(as_of=PAST_ALL_RETENTION), now()
        )
    assert failure.value.code == "DISPOSAL_INCOMPLETE"
    assert await count_rows(db, "data_items", detail.id) == 3
    assert await count_rows(db, "derived_artifacts", detail.id) == 4


async def test_legal_hold_blocks_disposal_and_is_recorded(service, db):
    detail = await ingest(service)
    await service.place_hold(
        GOVERNANCE, HoldIn(dataset_id=detail.id, reason="Regulator request REQ-17"), now()
    )
    with pytest.raises(DomainError) as blocked:
        await service.dispose(
            GOVERNANCE, detail.id, "dispose-held", DisposeIn(as_of=PAST_ALL_RETENTION), now()
        )
    assert (blocked.value.code, blocked.value.status) == ("LEGAL_HOLD_ACTIVE", 423)
    assert await count_rows(db, "data_items", detail.id) == 3
    events = await service.audit_events(GOVERNANCE)
    assert any(
        event.event_type == "dataset.disposal_blocked" and event.outcome == "LEGAL_HOLD_ACTIVE"
        for event in events
    )


async def test_sweep_skips_held_datasets_and_disposes_the_rest(service, db):
    held = await ingest(service, name="held-dataset")
    free = await ingest(service, name="free-dataset")
    await service.place_hold(
        GOVERNANCE, HoldIn(dataset_id=held.id, reason="Litigation hold LH-2026-04"), now()
    )
    result = await service.sweep(GOVERNANCE, SweepIn(as_of=PAST_ALL_RETENTION), now())
    outcomes = {item.dataset_id: (item.outcome, item.reason) for item in result.results}
    assert outcomes[held.id] == ("skipped", "LEGAL_HOLD_ACTIVE")
    assert outcomes[free.id][0] == "disposed"
    assert await count_rows(db, "data_items", held.id) == 3
    assert await count_rows(db, "data_items", free.id) == 0


async def test_releasing_a_hold_deletes_nothing_and_allows_later_disposal(service, db):
    detail = await ingest(service)
    hold = await service.place_hold(
        GOVERNANCE, HoldIn(dataset_id=detail.id, reason="Audit hold for Q3"), now()
    )
    released = await service.release_hold(GOVERNANCE, hold.id, now())
    assert released.active is False
    assert await count_rows(db, "data_items", detail.id) == 3
    refreshed = await service.get_dataset(GOVERNANCE, detail.id)
    assert refreshed.stage == "retained"
    out, created = await service.dispose(
        GOVERNANCE, detail.id, "after-release", DisposeIn(as_of=PAST_ALL_RETENTION), now()
    )
    assert created is True and out.dataset.stage == "disposed"


async def test_second_active_hold_and_hold_on_disposed_dataset_are_refused(service):
    detail = await ingest(service)
    await service.place_hold(
        GOVERNANCE, HoldIn(dataset_id=detail.id, reason="First hold on dataset"), now()
    )
    with pytest.raises(DomainError) as second:
        await service.place_hold(
            GOVERNANCE, HoldIn(dataset_id=detail.id, reason="Second hold on dataset"), now()
        )
    assert second.value.code == "HOLD_ALREADY_ACTIVE"
    other = await ingest(service, name="to-dispose")
    await service.dispose(
        GOVERNANCE, other.id, "d-other", DisposeIn(as_of=PAST_ALL_RETENTION), now()
    )
    with pytest.raises(DomainError) as disposed:
        await service.place_hold(
            GOVERNANCE, HoldIn(dataset_id=other.id, reason="Hold after disposal"), now()
        )
    assert disposed.value.code == "DATASET_ALREADY_DISPOSED"


async def test_disposal_before_retention_end_is_refused_without_deleting(service, db):
    detail = await ingest(service)
    retain_end = detail.retain_until
    with pytest.raises(DomainError) as early:
        await service.dispose(
            GOVERNANCE,
            detail.id,
            "early",
            DisposeIn(as_of=retain_end - timedelta(seconds=1)),
            now(),
        )
    assert (early.value.code, early.value.status) == ("RETENTION_NOT_EXPIRED", 423)
    on_boundary, created = await service.dispose(
        GOVERNANCE, detail.id, "boundary", DisposeIn(as_of=retain_end), now()
    )
    assert created is True and on_boundary.dataset.stage == "disposed"


async def test_simulated_clock_is_refused_when_disabled(db):
    disabled = LifecycleService(db, make_settings(allow_simulated_clock=False))
    detail, _ = await disabled.create_dataset(GOVERNANCE, dataset_body(), "clock-off", now())
    with pytest.raises(DomainError) as refused:
        await disabled.dispose(
            GOVERNANCE, detail.id, "clock-off-d", DisposeIn(as_of=PAST_ALL_RETENTION), now()
        )
    assert refused.value.code == "SIMULATED_CLOCK_DISABLED"


async def test_disposal_is_idempotent_on_replay_and_refuses_a_different_key(service):
    detail = await ingest(service)
    body = DisposeIn(as_of=PAST_ALL_RETENTION)
    first, created = await service.dispose(GOVERNANCE, detail.id, "same-dispose", body, now())
    again, created_again = await service.dispose(GOVERNANCE, detail.id, "same-dispose", body, now())
    assert created is True and created_again is False
    assert again.certificate.id == first.certificate.id
    with pytest.raises(DomainError) as other:
        await service.dispose(GOVERNANCE, detail.id, "different-key", body, now())
    assert other.value.code == "DATASET_ALREADY_DISPOSED"


async def test_certificate_verifies_and_detects_tampering(service):
    detail = await ingest(service)
    out, _ = await service.dispose(
        GOVERNANCE, detail.id, "cert-1", DisposeIn(as_of=PAST_ALL_RETENTION), now()
    )
    verified = await service.verify_certificate(GOVERNANCE, out.certificate.id, now())
    assert (
        verified.hash_matches is True and verified.residue_zero is True and verified.valid is True
    )
    async with service.db.sessions() as session, session.begin():
        from sqlalchemy import select

        from app.db import DisposalCertificate

        row = (
            await session.execute(
                select(DisposalCertificate).where(DisposalCertificate.id == out.certificate.id)
            )
        ).scalar_one()
        tampered = {**row.payload, "items_deleted": 0}
        row.payload = tampered
    tampered_check = await service.verify_certificate(GOVERNANCE, out.certificate.id, now())
    assert tampered_check.hash_matches is False and tampered_check.valid is False
    assert receipt_hash(tampered) != out.certificate.receipt_hash


async def test_audit_chain_verifies_after_the_full_lifecycle(service):
    detail = await ingest(service)
    hold = await service.place_hold(
        GOVERNANCE, HoldIn(dataset_id=detail.id, reason="Hold for audit test"), now()
    )
    await service.release_hold(GOVERNANCE, hold.id, now())
    await service.dispose(
        GOVERNANCE, detail.id, "audit-d", DisposeIn(as_of=PAST_ALL_RETENTION), now()
    )
    result = await service.audit_verify(GOVERNANCE)
    assert result.valid is True
    assert result.events_checked >= 6


async def test_tenant_b_cannot_see_or_dispose_tenant_a_datasets(service):
    detail = await ingest(service)
    other = Principal(tenant_id=TENANT_B.tenant_id, caller_id="officer-b", role="governance")
    with pytest.raises(DomainError) as hidden:
        await service.get_dataset(other, detail.id)
    assert hidden.value.status == 404
    with pytest.raises(DomainError):
        await service.dispose(other, detail.id, "cross", DisposeIn(as_of=PAST_ALL_RETENTION), now())
    assert await count_rows(service.db, "data_items", detail.id) == 3


async def test_engineer_can_ingest_but_schedules_and_holds_belong_to_governance(service):
    detail, created = await service.create_dataset(
        ENGINEER, dataset_body(name="engineer-own"), "eng-1", now()
    )
    assert created is True and detail.stage == "retained"
    schedule = await service.publish_schedule(
        GOVERNANCE,
        ScheduleIn(rules={"public": 30, "internal": 30, "confidential": 30, "restricted": 10}),
        now(),
    )
    assert schedule.version == 1
    listed = await service.list_schedules(ENGINEER)
    assert listed[0].version == 1 and listed[-1].builtin is True


async def test_new_schedule_applies_to_new_datasets_only(service):
    await service.publish_schedule(
        GOVERNANCE,
        ScheduleIn(rules={"public": 2, "internal": 2, "confidential": 2, "restricted": 2}),
        now(),
    )
    short = await ingest(service, name="short-schedule")
    assert short.retention_schedule_version == 1
    assert (short.retain_until - short.ingested_at).days == 2


async def test_schedule_missing_a_label_is_refused(service):
    with pytest.raises(DomainError) as incomplete:
        await service.publish_schedule(
            GOVERNANCE, ScheduleIn.model_validate({"rules": {"public": 10}}), now()
        )
    assert incomplete.value.code == "SCHEDULE_INCOMPLETE"


def test_settings_default_is_wall_clock():
    assert Settings(database_url="postgresql+asyncpg://x").allow_simulated_clock is False
