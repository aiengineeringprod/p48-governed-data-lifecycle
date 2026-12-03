"""Governance rule: retention and disposal schedule.

A dataset is kept no longer than its shortest-lived item. Restricted items have the shortest
period, which is data minimisation: the most sensitive material is kept for the least time.
The retention end is inclusive: a dataset becomes eligible on the day its period ends.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from ..contracts import LABELS, Label

BUILTIN_VERSION = 0
DEFAULT_RULES: dict[str, int] = {
    "public": 1825,
    "internal": 1095,
    "confidential": 730,
    "restricted": 365,
}
MIN_DAYS = 1
MAX_DAYS = 3650


def missing_labels(rules: dict[str, int]) -> list[str]:
    return [label for label in LABELS if label not in rules]


def out_of_range_labels(rules: dict[str, int]) -> list[str]:
    return [label for label, days in rules.items() if not MIN_DAYS <= days <= MAX_DAYS]


def retention_days(labels: Iterable[Label], rules: dict[str, int]) -> int:
    """Shortest period among the labels present in the dataset."""
    days = [rules[label] for label in labels]
    if not days:
        raise ValueError("a dataset needs at least one label to be scheduled")
    return min(days)


def retain_until(ingested_at: datetime, days: int) -> datetime:
    return ingested_at + timedelta(days=days)


def is_expired(retain_until_at: datetime | None, as_of: datetime) -> bool:
    """Inclusive boundary: as_of equal to the retention end counts as expired."""
    return retain_until_at is not None and as_of >= retain_until_at
