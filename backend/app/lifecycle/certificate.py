"""Disposal certificate: the receipt that proves a dataset was removed.

The payload holds counts and decisions, never content. The receipt hash covers the whole payload,
so any edit to the stored certificate fails the hash check. Verification also recounts residue
now, so a certificate is valid only while the dataset is still empty of content.
"""

from datetime import datetime
from typing import Any

from ..contracts import CONTRACT_VERSION, canonical_json, sha256_text
from ..governance.disposal_gate import POLICY_VERSION


def dataset_ref(tenant_id: str, dataset_id: str) -> str:
    """Pseudonymous reference to the dataset, so the certificate names it without its id being exposed in logs."""
    return sha256_text(f"{tenant_id}:{dataset_id}")


def receipt_hash(payload: dict[str, Any]) -> str:
    return sha256_text(canonical_json(payload))


def build_payload(
    *,
    tenant_id: str,
    dataset_id: str,
    source_name: str,
    label_counts: dict[str, int],
    items_deleted: int,
    artifacts_deleted: int,
    edges_deleted: int,
    residue_after: dict[str, int],
    retention_schedule_version: int | None,
    retain_until: datetime | None,
    evaluated_as_of: datetime,
    clock: str,
    disposed_by: str,
    disposed_at: datetime,
) -> dict[str, Any]:
    return {
        "contract": CONTRACT_VERSION,
        "status": "verified",
        "tenant_id": tenant_id,
        "dataset_id": dataset_id,
        "dataset_ref": dataset_ref(tenant_id, dataset_id),
        "source_name": source_name,
        "label_counts": dict(sorted(label_counts.items())),
        "items_deleted": items_deleted,
        "artifacts_deleted": artifacts_deleted,
        "lineage_edges_deleted": edges_deleted,
        "residue_after": residue_after,
        "retention_schedule_version": retention_schedule_version,
        "retain_until": retain_until.isoformat() if retain_until else None,
        "hold_check": "no active legal hold at evaluation",
        "evaluated_as_of": evaluated_as_of.isoformat(),
        "clock": clock,
        "policy_version": POLICY_VERSION,
        "disposed_by": disposed_by,
        "disposed_at": disposed_at.isoformat(),
    }
