"""Stage 2: classified. Every item gets a sensitivity label, its matched rules and a reason.

The dataset takes the highest label among its items. Classification happens before any copy is
derived or any retention period is set, because both depend on the label.
"""

from collections import Counter
from datetime import datetime

from ..contracts import LABEL_RANK, Label
from ..db import DataItem, Dataset
from ..governance.classification_rules import Decision, decide, highest_label
from .timeline import append_stage


def classify(dataset: Dataset, items: list[DataItem], now: datetime) -> list[Decision]:
    decisions: list[Decision] = []
    for item in items:
        decision = decide(item.content, item.declared_label)
        item.label = decision.label
        item.matched_rules = list(decision.matched_rules)
        item.label_reason = decision.reason[:200]
        decisions.append(decision)
    dataset.label = highest_label([item.label for item in items])
    counts = Counter(item.label for item in items)
    summary = ", ".join(
        f"{label} {counts[label]}"
        for label in sorted(counts, key=lambda name: LABEL_RANK[name], reverse=True)
    )
    append_stage(dataset, "classified", now, f"labels: {summary}; dataset label {dataset.label}")
    return decisions


def label_counts(items: list[DataItem]) -> dict[Label, int]:
    counts: dict[Label, int] = {}
    for item in items:
        counts[item.label] = counts.get(item.label, 0) + 1
    return counts
