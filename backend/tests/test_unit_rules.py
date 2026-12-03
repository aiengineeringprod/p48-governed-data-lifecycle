"""Unit tests: retention schedule, disposal gate, legal hold, lineage completeness, contracts, audit.

Pure logic only. The database-backed behaviour is covered in test_lifecycle_db.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.contracts import LABEL_RANK, DatasetCreate, Principal, ScheduleIn, canonical_json
from app.governance.audit_chain import GENESIS_HASH, event_digest
from app.governance.disposal_gate import evaluate_disposal
from app.governance.legal_hold import placement_error, release_error
from app.governance.lineage_completeness import check_lineage
from app.governance.retention_schedule import (
    DEFAULT_RULES,
    is_expired,
    missing_labels,
    out_of_range_labels,
    retain_until,
    retention_days,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


def test_default_schedule_keeps_restricted_shortest_for_minimisation():
    assert (
        DEFAULT_RULES["restricted"]
        < DEFAULT_RULES["confidential"]
        < DEFAULT_RULES["internal"]
        < DEFAULT_RULES["public"]
    )
    assert LABEL_RANK["restricted"] > LABEL_RANK["public"]


def test_dataset_retention_is_the_shortest_period_among_its_labels():
    assert retention_days(["public", "restricted"], DEFAULT_RULES) == DEFAULT_RULES["restricted"]
    assert retention_days(["public"], DEFAULT_RULES) == DEFAULT_RULES["public"]
    with pytest.raises(ValueError):
        retention_days([], DEFAULT_RULES)


def test_retention_boundary_is_inclusive_on_the_end_instant():
    end = retain_until(START, 365)
    assert is_expired(end, end) is True
    assert is_expired(end - timedelta(seconds=1), end) is True
    assert is_expired(end, end - timedelta(seconds=1)) is False
    assert is_expired(None, end) is False


def test_schedule_rules_must_cover_every_label_within_range():
    complete = dict(DEFAULT_RULES)
    assert missing_labels(complete) == []
    assert missing_labels({"public": 10}) == ["internal", "confidential", "restricted"]
    assert out_of_range_labels(
        {"public": 0, "internal": 3651, "confidential": 1, "restricted": 3650}
    ) == [
        "public",
        "internal",
    ]


def test_disposal_gate_checks_disposed_then_hold_then_retention():
    as_of = START + timedelta(days=400)
    end = START + timedelta(days=365)
    already = evaluate_disposal(disposed=True, hold_active=True, retain_until_at=end, as_of=as_of)
    assert (already.code, already.status) == ("DATASET_ALREADY_DISPOSED", 409)
    held = evaluate_disposal(disposed=False, hold_active=True, retain_until_at=end, as_of=as_of)
    assert (held.code, held.status) == ("LEGAL_HOLD_ACTIVE", 423)
    early = evaluate_disposal(disposed=False, hold_active=False, retain_until_at=end, as_of=START)
    assert (early.code, early.status) == ("RETENTION_NOT_EXPIRED", 423)
    ok = evaluate_disposal(disposed=False, hold_active=False, retain_until_at=end, as_of=as_of)
    assert ok.allowed is True and ok.code is None


def test_legal_hold_placement_and_release_rules():
    assert placement_error(disposed=False, active_hold_exists=False) is None
    assert placement_error(disposed=False, active_hold_exists=True)[0] == "HOLD_ALREADY_ACTIVE"
    assert placement_error(disposed=True, active_hold_exists=False)[0] == "DATASET_ALREADY_DISPOSED"
    assert release_error(hold_is_active=True) is None
    assert release_error(hold_is_active=False)[0] == "HOLD_NOT_ACTIVE"


GOOD_EDGES = [
    ("source:crm", "item:i1", "ingested"),
    ("source:crm", "item:i2", "ingested"),
    ("item:i1", "artifact:a1", "derived"),
    ("item:i2", "artifact:a2", "derived"),
    ("item:i1", "artifact:d", "derived"),
    ("item:i2", "artifact:d", "derived"),
]


def test_lineage_is_complete_when_every_node_traces_to_the_source():
    report = check_lineage(
        source_id="source:crm",
        item_ids=["i1", "i2"],
        artifact_ids=["a1", "a2", "d"],
        edges=GOOD_EDGES,
    )
    assert report.complete is True
    assert report.missing == []


def test_lineage_reports_a_missing_ingest_edge():
    edges = [edge for edge in GOOD_EDGES if edge != ("source:crm", "item:i2", "ingested")]
    report = check_lineage(
        source_id="source:crm", item_ids=["i1", "i2"], artifact_ids=["a1", "a2", "d"], edges=edges
    )
    assert report.complete is False
    assert any("item:i2 has no ingested edge" in message for message in report.missing)


def test_lineage_reports_an_orphan_artifact_and_a_derivation_from_a_non_item():
    edges = GOOD_EDGES + [("artifact:a1", "artifact:x", "derived")]
    report = check_lineage(
        source_id="source:crm",
        item_ids=["i1", "i2"],
        artifact_ids=["a1", "a2", "d", "x"],
        edges=edges,
    )
    assert report.complete is False
    assert any("non-item artifact:a1" in message for message in report.missing)
    assert any("artifact:x has no derivation edge" in message for message in report.missing)


def test_lineage_reports_an_item_with_no_derived_artifact():
    edges = [edge for edge in GOOD_EDGES if edge[0] != "item:i2" or edge[2] == "ingested"]
    report = check_lineage(
        source_id="source:crm", item_ids=["i1", "i2"], artifact_ids=["a1", "d"], edges=edges
    )
    assert report.complete is False
    assert any("item:i2 has no derived artifact" in message for message in report.missing)


def test_contracts_forbid_tenant_identity_in_the_body():
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate(
            {
                "name": "renewal",
                "purpose": "Renewal follow-up",
                "source_name": "crm-export",
                "items": [{"content": "hello"}],
                "tenant_id": "tenant-b",
            }
        )


def test_contracts_bound_sizes_and_source_names():
    base = {
        "name": "renewal",
        "purpose": "Renewal follow-up",
        "source_name": "crm-export",
        "items": [{"content": "x"}],
    }
    assert DatasetCreate.model_validate(base).source_name == "crm-export"
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate({**base, "source_name": "CRM Export"})
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate({**base, "items": []})
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate({**base, "items": [{"content": "x"}] * 51})
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate(
            {**base, "items": [{"content": "x", "declared_label": "secret"}]}
        )


def test_schedule_contract_rejects_out_of_range_and_unknown_labels():
    assert ScheduleIn.model_validate({"rules": DEFAULT_RULES}).rules["public"] == 1825
    with pytest.raises(ValidationError):
        ScheduleIn.model_validate({"rules": {**DEFAULT_RULES, "public": 0}})
    with pytest.raises(ValidationError):
        ScheduleIn.model_validate({"rules": {**DEFAULT_RULES, "secret": 10}})


def test_fingerprint_is_stable_and_sensitive_to_content():
    first = DatasetCreate.model_validate(
        {
            "name": "renewal",
            "purpose": "Renewal follow-up",
            "source_name": "crm-export",
            "items": [{"content": "a"}],
        }
    )
    same = DatasetCreate.model_validate(
        {
            "name": "renewal",
            "purpose": "Renewal follow-up",
            "source_name": "crm-export",
            "items": [{"content": "a"}],
        }
    )
    changed = DatasetCreate.model_validate(
        {
            "name": "renewal",
            "purpose": "Renewal follow-up",
            "source_name": "crm-export",
            "items": [{"content": "b"}],
        }
    )
    assert first.fingerprint() == same.fingerprint()
    assert first.fingerprint() != changed.fingerprint()


def test_audit_digest_changes_when_any_field_changes_and_links_to_genesis():
    fields = {
        "tenant_id": "tenant-a",
        "tenant_seq": 1,
        "event_type": "dataset.ingested",
        "actor": "engineer-1",
        "resource": "dataset:x",
        "outcome": "completed",
        "policy_version": "p48.disposal-gate.v1",
        "occurred_at": "2026-01-01T00:00:00",
        "payload": {"items": 3},
        "prev_hash": GENESIS_HASH,
    }
    base = event_digest(**fields)
    assert base == event_digest(**fields)
    assert base != event_digest(**{**fields, "payload": {"items": 4}})
    assert base != event_digest(**{**fields, "outcome": "blocked"})
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_principal_rejects_extra_fields():
    with pytest.raises(ValidationError):
        Principal.model_validate(
            {"tenant_id": "t", "caller_id": "c", "role": "engineer", "extra": 1}
        )
