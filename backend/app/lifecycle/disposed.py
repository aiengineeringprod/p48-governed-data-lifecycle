"""Stage 4b: disposed. Copies go first, then lineage, then source items. Residue is then counted.

Order matters. Derived artifacts are removed before the items they were computed from, and the
lineage edges that point at them go with them. If the recount finds anything left, the
exception rolls back the whole transaction, so a dataset is never left half deleted. On success
the dataset row is tombstoned (name and purpose cleared, no content) and a certificate is written.

The caller must hold the dataset row lock and must already have passed the disposal gate.
"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..contracts import DomainError, Principal
from ..db import DataItem, Dataset, DerivedArtifact, DisposalCertificate, LineageEdge
from ..governance.residue_check import is_clear, residue_counts
from .certificate import build_payload, receipt_hash
from .classified import label_counts
from .timeline import append_stage


async def dispose_dataset(
    session: AsyncSession,
    *,
    dataset: Dataset,
    principal: Principal,
    idempotency_key: str,
    evaluated_as_of: datetime,
    clock: str,
    now: datetime,
) -> DisposalCertificate:
    items = list(
        (await session.execute(select(DataItem).where(DataItem.dataset_id == dataset.id))).scalars()
    )
    counts_before = await residue_counts(session, dataset.id)
    counts_by_label = label_counts(items)
    retention_version = dataset.retention_schedule_version
    retain_end = dataset.retain_until
    source_name = dataset.source_name

    await session.execute(delete(DerivedArtifact).where(DerivedArtifact.dataset_id == dataset.id))
    await session.execute(delete(LineageEdge).where(LineageEdge.dataset_id == dataset.id))
    await session.execute(delete(DataItem).where(DataItem.dataset_id == dataset.id))

    residue = await residue_counts(session, dataset.id)
    if not is_clear(residue):
        # Raising here rolls back every delete above. Nothing is half removed.
        raise DomainError(
            500,
            "DISPOSAL_INCOMPLETE",
            "Residue remained after deletion, so the disposal was rolled back",
            "internal",
        )

    dataset.status = "disposed"
    dataset.name = "disposed"
    dataset.purpose = "disposed"
    dataset.item_count = 0
    dataset.disposed_at = now
    append_stage(
        dataset,
        "disposed",
        now,
        f"removed {counts_before['data_items']} items, {counts_before['derived_artifacts']} artifacts, "
        f"{counts_before['lineage_edges']} lineage edges; residue 0",
    )

    payload = build_payload(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        source_name=source_name,
        label_counts=counts_by_label,
        items_deleted=counts_before["data_items"],
        artifacts_deleted=counts_before["derived_artifacts"],
        edges_deleted=counts_before["lineage_edges"],
        residue_after=residue,
        retention_schedule_version=retention_version,
        retain_until=retain_end,
        evaluated_as_of=evaluated_as_of,
        clock=clock,
        disposed_by=principal.caller_id,
        disposed_at=now,
    )
    certificate = DisposalCertificate(
        id=str(uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        dataset_ref=payload["dataset_ref"],
        status="verified",
        payload=payload,
        receipt_hash=receipt_hash(payload),
        idempotency_key=idempotency_key,
        disposed_by=principal.caller_id,
        disposed_at=now,
    )
    session.add(certificate)
    await session.flush()
    return certificate
