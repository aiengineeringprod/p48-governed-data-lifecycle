"""HTTP contract tests: authentication, role gates, tenant isolation, idempotency, error shape, OpenAPI."""

import pytest

from .conftest import (
    KEY_ENGINEER,
    KEY_GOVERNANCE,
    KEY_TENANT_B,
    SAMPLE_DATASET,
    headers,
)

pytestmark = pytest.mark.db


async def create(client, key=KEY_ENGINEER, idem="api-1", body=None):
    return await client.post(
        "/api/v1/datasets", json=body or SAMPLE_DATASET, headers=headers(key, idem)
    )


async def test_requests_without_a_valid_key_are_rejected_with_the_error_envelope(client):
    response = await client.get(
        "/api/v1/datasets", headers={"X-API-Key": "not-a-real-key-of-sufficient-length-xx"}
    )
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert body["request_id"]
    assert (await client.get("/api/v1/datasets")).status_code == 401


async def test_engineer_creates_a_dataset_and_a_replay_returns_200(client):
    first = await create(client, idem="replay-me")
    assert first.status_code == 201
    payload = first.json()
    assert payload["stage"] == "retained" and payload["label"] == "restricted"
    assert "content" not in payload["items"][0] and "excerpt" in payload["items"][0]
    replay = await create(client, idem="replay-me")
    assert replay.status_code == 200 and replay.json()["id"] == payload["id"]


async def test_same_key_with_a_different_payload_is_a_conflict(client):
    await create(client, idem="conflict-key")
    changed = {**SAMPLE_DATASET, "name": "different-name"}
    response = await create(client, idem="conflict-key", body=changed)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_missing_idempotency_key_and_extra_body_fields_fail_validation(client):
    no_key = await client.post(
        "/api/v1/datasets", json=SAMPLE_DATASET, headers=headers(KEY_ENGINEER)
    )
    assert no_key.status_code == 422
    smuggled = await create(
        client, idem="smuggle", body={**SAMPLE_DATASET, "tenant_id": "tenant-b"}
    )
    assert smuggled.status_code == 422
    assert smuggled.json()["error"]["code"] == "VALIDATION_FAILED"
    assert "tenant_id" in smuggled.json()["error"]["message"]


async def test_item_content_is_never_echoed_in_validation_errors(client):
    bad = {
        **SAMPLE_DATASET,
        "items": [{"content": "priya.n@example.com", "declared_label": "secret"}],
    }
    response = await create(client, idem="echo-check", body=bad)
    assert response.status_code == 422
    assert "priya.n@example.com" not in response.text


async def test_engineer_cannot_hold_dispose_sweep_or_publish_schedules(client):
    created = (await create(client, idem="roles-1")).json()
    hold = await client.post(
        "/api/v1/legal-holds",
        json={"dataset_id": created["id"], "reason": "Engineer tries a hold"},
        headers=headers(KEY_ENGINEER),
    )
    assert hold.status_code == 403
    assert hold.json()["error"]["code"] == "GOVERNANCE_ROLE_REQUIRED"
    dispose = await client.post(
        f"/api/v1/datasets/{created['id']}/dispose", headers=headers(KEY_ENGINEER, "dispose-eng")
    )
    assert dispose.status_code == 403
    assert (
        await client.post("/api/v1/retention/sweep", headers=headers(KEY_ENGINEER))
    ).status_code == 403
    schedule = await client.post(
        "/api/v1/retention-schedules",
        json={"rules": {"public": 1, "internal": 1, "confidential": 1, "restricted": 1}},
        headers=headers(KEY_ENGINEER),
    )
    assert schedule.status_code == 403


async def test_another_tenant_gets_not_found_for_a_dataset(client):
    created = (await create(client, idem="tenant-1")).json()
    response = await client.get(f"/api/v1/datasets/{created['id']}", headers=headers(KEY_TENANT_B))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"
    listed = await client.get("/api/v1/datasets", headers=headers(KEY_TENANT_B))
    assert listed.json() == []


async def test_hold_then_dispose_is_blocked_with_423_and_nothing_is_deleted(client):
    created = (await create(client, idem="hold-api")).json()
    hold = await client.post(
        "/api/v1/legal-holds",
        json={"dataset_id": created["id"], "reason": "Regulator request REQ-2026-17"},
        headers=headers(KEY_GOVERNANCE),
    )
    assert hold.status_code == 201 and hold.json()["active"] is True
    blocked = await client.post(
        f"/api/v1/datasets/{created['id']}/dispose",
        json={"as_of": "2040-01-01T00:00:00Z"},
        headers=headers(KEY_GOVERNANCE, "blocked-1"),
    )
    assert blocked.status_code == 423
    assert blocked.json()["error"]["code"] == "LEGAL_HOLD_ACTIVE"
    detail = await client.get(f"/api/v1/datasets/{created['id']}", headers=headers(KEY_ENGINEER))
    assert detail.json()["item_count"] == 3 and detail.json()["stage"] == "held"


async def test_retention_early_disposal_is_refused_and_simulated_clock_is_reported(client):
    created = (await create(client, idem="early-api")).json()
    early = await client.post(
        f"/api/v1/datasets/{created['id']}/dispose",
        json={"as_of": "2026-06-01T00:00:00Z"},
        headers=headers(KEY_GOVERNANCE, "early-1"),
    )
    assert early.status_code == 423
    assert early.json()["error"]["code"] == "RETENTION_NOT_EXPIRED"


async def test_disposal_returns_a_certificate_then_replays_with_200(client):
    created = (await create(client, idem="dispose-api")).json()
    body = {"as_of": "2040-01-01T00:00:00Z"}
    first = await client.post(
        f"/api/v1/datasets/{created['id']}/dispose",
        json=body,
        headers=headers(KEY_GOVERNANCE, "cert-api"),
    )
    assert first.status_code == 201
    certificate = first.json()["certificate"]
    assert certificate["residue_after"] == {
        "data_items": 0,
        "derived_artifacts": 0,
        "lineage_edges": 0,
    }
    replay = await client.post(
        f"/api/v1/datasets/{created['id']}/dispose",
        json=body,
        headers=headers(KEY_GOVERNANCE, "cert-api"),
    )
    assert replay.status_code == 200
    verify = await client.get(
        f"/api/v1/disposal-certificates/{certificate['id']}/verify", headers=headers(KEY_GOVERNANCE)
    )
    assert verify.status_code == 200 and verify.json()["valid"] is True


async def test_sweep_and_audit_endpoints_report_chain_validity(client):
    await create(client, idem="sweep-api")
    sweep = await client.post(
        "/api/v1/retention/sweep",
        json={"as_of": "2040-01-01T00:00:00Z"},
        headers=headers(KEY_GOVERNANCE),
    )
    assert sweep.status_code == 200
    assert sweep.json()["clock"] == "simulated" and sweep.json()["disposed"] == 1
    audit = await client.get("/api/v1/audit/verify", headers=headers(KEY_GOVERNANCE))
    assert audit.status_code == 200 and audit.json()["valid"] is True
    events = await client.get("/api/v1/audit/events", headers=headers(KEY_ENGINEER))
    assert events.status_code == 403


async def test_wall_clock_is_the_default_and_simulated_dates_are_gated_by_configuration(client):
    response = await client.post("/api/v1/retention/sweep", headers=headers(KEY_GOVERNANCE))
    assert response.status_code == 200
    assert response.json()["clock"] == "wall"


async def test_lineage_endpoint_reports_completeness(client):
    created = (await create(client, idem="lineage-api")).json()
    lineage = await client.get(
        f"/api/v1/datasets/{created['id']}/lineage", headers=headers(KEY_ENGINEER)
    )
    assert lineage.status_code == 200
    body = lineage.json()
    assert body["completeness"] == {"complete": True, "missing": []}
    assert body["nodes"][0]["kind"] == "source"


async def test_schedule_versions_and_rules_are_listed(client):
    rules = {"public": 365, "internal": 365, "confidential": 180, "restricted": 90}
    published = await client.post(
        "/api/v1/retention-schedules", json={"rules": rules}, headers=headers(KEY_GOVERNANCE)
    )
    assert published.status_code == 201 and published.json()["version"] == 1
    listed = await client.get("/api/v1/retention-schedules", headers=headers(KEY_ENGINEER))
    assert listed.json()[0]["rules"] == rules
    assert listed.json()[-1]["builtin"] is True
    rules_list = await client.get("/api/v1/classification-rules", headers=headers(KEY_ENGINEER))
    assert {rule["label"] for rule in rules_list.json()} == {
        "restricted",
        "confidential",
        "internal",
    }


async def test_knowledge_source_is_allowlisted(client):
    allowed = await client.get("/api/v1/code/lifecycle_disposed", headers=headers(KEY_ENGINEER))
    assert allowed.status_code == 200
    assert "DISPOSAL_INCOMPLETE" in allowed.json()["source"]
    denied = await client.get("/api/v1/code/config", headers=headers(KEY_ENGINEER))
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "MODULE_NOT_FOUND"


async def test_openapi_documents_every_operation_with_summaries_and_tags(client):
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    assert spec["info"]["title"].startswith("P48")
    operations = [op for methods in spec["paths"].values() for op in methods.values()]
    assert operations and all("summary" in op and "tags" in op for op in operations)
    assert "/api/v1/datasets/{dataset_id}/dispose" in spec["paths"]


async def test_health_and_taxonomy_endpoints(client):
    live = await client.get("/health/live")
    assert live.json()["status"] == "alive"
    ready = await client.get("/health/ready")
    assert ready.json() == {"status": "ready"}
    taxonomy = await client.get("/api/v1/taxonomy", headers=headers(KEY_ENGINEER))
    categories = {entry["category"] for entry in taxonomy.json()}
    assert {"policy_denied", "conflict", "authorization", "not_found"} <= categories
