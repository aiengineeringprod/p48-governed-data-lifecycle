"""Stage 3: retained. The dataset receives a retention end from the schedule in force.

The schedule version is stored on the dataset, so a later schedule change does not silently move
the end date of data that was already ingested.
"""

from datetime import datetime

from ..db import DataItem, Dataset
from ..governance.retention_schedule import retain_until, retention_days
from .timeline import append_stage


def retain(
    dataset: Dataset,
    items: list[DataItem],
    *,
    schedule_version: int,
    rules: dict[str, int],
    now: datetime,
) -> datetime:
    days = retention_days([item.label for item in items], rules)
    end = retain_until(dataset.ingested_at, days)
    dataset.retention_schedule_version = schedule_version
    dataset.retain_until = end
    append_stage(
        dataset,
        "retained",
        now,
        f"kept until {end.date().isoformat()} ({days} days, schedule v{schedule_version})",
    )
    return end
