"""Stage 4a: held. A legal hold freezes a dataset. Placing or releasing a hold deletes nothing.

The hold row is the evidence of the order; the stage log entry is the timeline. The placement and
release rules themselves live in governance/legal_hold.py.
"""

from datetime import datetime
from uuid import uuid4

from ..contracts import HoldIn, Principal
from ..db import Dataset, LegalHold
from .timeline import append_stage


def place(dataset: Dataset, principal: Principal, body: HoldIn, now: datetime) -> LegalHold:
    hold = LegalHold(
        id=str(uuid4()),
        tenant_id=principal.tenant_id,
        dataset_id=dataset.id,
        reason=body.reason,
        placed_by=principal.caller_id,
        placed_at=now,
        released_by=None,
        released_at=None,
    )
    append_stage(dataset, "held", now, f"legal hold placed by {principal.caller_id}")
    return hold


def release(dataset: Dataset, hold: LegalHold, principal: Principal, now: datetime) -> None:
    hold.released_by = principal.caller_id
    hold.released_at = now
    append_stage(
        dataset, "released", now, f"legal hold released by {principal.caller_id}; nothing deleted"
    )
