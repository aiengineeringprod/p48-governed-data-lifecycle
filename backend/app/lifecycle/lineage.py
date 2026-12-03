"""Lineage: source -> item -> derived artifact, recorded as edges in the database.

Every item gets an "ingested" edge from the source node. Every derived copy gets a "derived" edge
from each item it was computed from. The redacted excerpt for an item derives from that item
alone; the dataset digest derives from all items. Completeness is checked by
governance/lineage_completeness.py before the lifecycle transaction commits.
"""

from uuid import uuid4

from ..contracts import canonical_json, sha256_text
from ..db import DataItem, Dataset, DerivedArtifact, LineageEdge
from ..governance.redaction import redact


def source_node(dataset: Dataset) -> str:
    return f"source:{dataset.source_name}"


def derive(
    dataset: Dataset, items: list[DataItem]
) -> tuple[list[DerivedArtifact], list[LineageEdge]]:
    artifacts: list[DerivedArtifact] = []
    edges: list[LineageEdge] = []

    def edge(from_id: str, to_id: str, relation: str) -> LineageEdge:
        return LineageEdge(
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
            from_id=from_id,
            to_id=to_id,
            relation=relation,
        )

    for item in items:
        edges.append(edge(source_node(dataset), f"item:{item.id}", "ingested"))
        excerpt = DerivedArtifact(
            id=str(uuid4()),
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
            kind="redacted_excerpt",
            label=item.label,
            content=redact(item.content),
        )
        artifacts.append(excerpt)
        edges.append(edge(f"item:{item.id}", f"artifact:{excerpt.id}", "derived"))

    hashes = sorted(item.content_sha256 for item in items)
    digest = DerivedArtifact(
        id=str(uuid4()),
        dataset_id=dataset.id,
        tenant_id=dataset.tenant_id,
        kind="dataset_digest",
        label=dataset.label or "public",
        content=canonical_json(
            {
                "dataset_id": dataset.id,
                "item_count": len(items),
                "label": dataset.label,
                "root_sha256": sha256_text("\n".join(hashes)),
            }
        ),
    )
    artifacts.append(digest)
    for item in items:
        edges.append(edge(f"item:{item.id}", f"artifact:{digest.id}", "derived"))
    return artifacts, edges
