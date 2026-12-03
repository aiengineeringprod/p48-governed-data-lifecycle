"""Governance rule: the disposal gate.

Every disposal, manual or from a sweep, goes through this one decision. Checks run in a fixed
order and the first failure wins: already disposed, then active legal hold, then retention not
yet ended at the evaluated date. The gate never deletes anything itself.
"""

from dataclasses import dataclass
from datetime import datetime

from .retention_schedule import is_expired

POLICY_VERSION = "p48.disposal-gate.v1"


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    code: str | None
    status: int | None
    reason: str


def evaluate_disposal(
    *,
    disposed: bool,
    hold_active: bool,
    retain_until_at: datetime | None,
    as_of: datetime,
) -> GateDecision:
    if disposed:
        return GateDecision(
            False, "DATASET_ALREADY_DISPOSED", 409, "The dataset is already disposed"
        )
    if hold_active:
        return GateDecision(False, "LEGAL_HOLD_ACTIVE", 423, "An active legal hold blocks disposal")
    if not is_expired(retain_until_at, as_of):
        return GateDecision(
            False,
            "RETENTION_NOT_EXPIRED",
            423,
            "The retention period has not ended at the evaluated date",
        )
    return GateDecision(True, None, None, "Retention ended and no hold is active")
