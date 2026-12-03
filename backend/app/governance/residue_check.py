"""Governance rule: zero residue after disposal.

Disposal is proven only by counting. After the deletes run, every table that can hold a copy of
a dataset's content is counted for that dataset id. Any non-zero count means the disposal is not
complete, and the transaction is rolled back so nothing is half-deleted.
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import DataItem, DerivedArtifact, LineageEdge


async def residue_counts(session: AsyncSession, dataset_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name, model in (
        ("data_items", DataItem),
        ("derived_artifacts", DerivedArtifact),
        ("lineage_edges", LineageEdge),
    ):
        result = await session.execute(
            select(func.count()).select_from(model).where(model.dataset_id == dataset_id)
        )
        counts[name] = int(result.scalar_one())
    return counts


def is_clear(counts: dict[str, int]) -> bool:
    return all(value == 0 for value in counts.values())
