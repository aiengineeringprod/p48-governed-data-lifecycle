"""Stage 1: ingested. Source items enter the lifecycle with their provenance and content hash.

Ingestion stores the items unclassified. The label is filled in by the classified stage in the
same transaction, so no item is ever visible without a label.
"""

from datetime import datetime
from uuid import uuid4

from ..contracts import DatasetCreate, Principal, sha256_text
from ..db import DataItem, Dataset
from .timeline import append_stage


def ingest(
    *,
    dataset_id: str,
    principal: Principal,
    body: DatasetCreate,
    idempotency_key: str,
    fingerprint: str,
    now: datetime,
) -> tuple[Dataset, list[DataItem]]:
    dataset = Dataset(
        id=dataset_id,
        tenant_id=principal.tenant_id,
        name=body.name,
        purpose=body.purpose,
        source_name=body.source_name,
        status="active",
        label=None,
        item_count=len(body.items),
        retention_schedule_version=None,
        retain_until=None,
        ingested_at=now,
        disposed_at=None,
        stage_log=[],
        created_by=principal.caller_id,
        idempotency_key=idempotency_key,
        fingerprint=fingerprint,
    )
    items = [
        DataItem(
            id=str(uuid4()),
            dataset_id=dataset_id,
            tenant_id=principal.tenant_id,
            position=position,
            content=item.content,
            content_sha256=sha256_text(item.content),
            declared_label=item.declared_label,
            label="public",  # placeholder: the classified stage sets the real label before commit
            matched_rules=[],
            label_reason="pending classification",
        )
        for position, item in enumerate(body.items)
    ]
    append_stage(dataset, "ingested", now, f"{len(items)} items loaded from {body.source_name}")
    return dataset, items
