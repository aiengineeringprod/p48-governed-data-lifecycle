"""Governance rule: legal holds.

One active hold per dataset. A hold blocks disposal and retention sweeps for that dataset.
Releasing a hold deletes nothing: the dataset returns to the retained stage and is disposed
only when its own retention period has ended and no other hold is active.
"""


def placement_error(*, disposed: bool, active_hold_exists: bool) -> tuple[str, str] | None:
    """Return (code, message) when a hold cannot be placed, otherwise None."""
    if disposed:
        return ("DATASET_ALREADY_DISPOSED", "A disposed dataset cannot be placed on hold")
    if active_hold_exists:
        return ("HOLD_ALREADY_ACTIVE", "This dataset already has an active legal hold")
    return None


def release_error(*, hold_is_active: bool) -> tuple[str, str] | None:
    if not hold_is_active:
        return ("HOLD_NOT_ACTIVE", "This legal hold was already released")
    return None
