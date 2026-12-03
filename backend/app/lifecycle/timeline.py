"""Stage log: the ordered, content-free timeline stored on each dataset.

Entries carry the stage name, a timestamp and a short detail. They never carry item text, so the
timeline stays readable after disposal and is safe to show in the UI.
"""

from datetime import datetime

from ..db import Dataset


def append_stage(dataset: Dataset, stage: str, at: datetime, detail: str) -> None:
    # Assign a new list so the JSONB change is detected by the ORM.
    dataset.stage_log = [
        *(dataset.stage_log or []),
        {"stage": stage, "at": at.isoformat(), "detail": detail[:200]},
    ]
