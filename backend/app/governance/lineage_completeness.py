"""Governance rule: lineage completeness.

A dataset's lineage is complete when every node can be traced back to the source:
  - every item has an "ingested" edge from the source node,
  - every item has at least one derived artifact,
  - every derived artifact has a "derived" edge from an item of the same dataset,
  - no derivation starts anywhere other than an item.
Node ids are "source:<name>", "item:<id>" and "artifact:<id>".
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CompletenessReport:
    complete: bool
    missing: list[str]


def check_lineage(
    *,
    source_id: str,
    item_ids: list[str],
    artifact_ids: list[str],
    edges: list[tuple[str, str, str]],
) -> CompletenessReport:
    """edges are (from_id, to_id, relation) tuples."""
    missing: list[str] = []
    item_nodes = {f"item:{item_id}" for item_id in item_ids}
    ingested = {
        to_id
        for from_id, to_id, relation in edges
        if relation == "ingested" and from_id == source_id
    }
    derived_from: dict[str, set[str]] = {}
    for from_id, to_id, relation in edges:
        if relation != "derived":
            continue
        if from_id not in item_nodes:
            missing.append(f"derivation starts at non-item {from_id}")
            continue
        derived_from.setdefault(to_id, set()).add(from_id)

    covered: set[str] = set().union(*derived_from.values()) if derived_from else set()
    for node in sorted(item_nodes):
        if node not in ingested:
            missing.append(f"{node} has no ingested edge from {source_id}")
        if node not in covered:
            missing.append(f"{node} has no derived artifact")
    for artifact_id in artifact_ids:
        if f"artifact:{artifact_id}" not in derived_from:
            missing.append(f"artifact:{artifact_id} has no derivation edge")
    return CompletenessReport(complete=not missing, missing=missing)
