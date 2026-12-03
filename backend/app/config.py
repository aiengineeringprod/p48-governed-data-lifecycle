"""Runtime configuration. Secrets come from the environment, never from source."""

import json
import os
from dataclasses import dataclass, field

from .contracts import Principal


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_keys: dict[str, Principal] = field(default_factory=dict)
    # Lab switch: lets a governance caller evaluate retention and disposal at a simulated date.
    # Off by default. A production deployment keeps it off so every decision uses the wall clock.
    allow_simulated_clock: bool = False
    # Deadlines per external call class, in seconds. Reads get the shorter one.
    deadline_read_s: float = 2.0
    deadline_write_s: float = 5.0
    # Total attempts for idempotent operations (1 = no retry) and the backoff window.
    retry_max_attempts: int = 3
    retry_backoff_base_s: float = 0.05
    retry_backoff_cap_s: float = 1.0
    # A missing write is reported not_applied only after this long, so an in-flight commit can land first.
    reconcile_grace_s: float = 10.0

    @classmethod
    def from_env(cls) -> "Settings":
        keys = json.loads(os.environ["AUTH_KEYS"])
        if not isinstance(keys, dict) or not keys:
            raise ValueError("AUTH_KEYS must be a non-empty object")
        if any(len(key) < 32 or key.startswith("replace-") for key in keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in keys.items()},
            allow_simulated_clock=os.getenv("ALLOW_SIMULATED_CLOCK", "false").lower()
            in {"1", "true", "yes"},
            deadline_read_s=_positive(os.getenv("DEADLINE_READ_S", "2.0"), "DEADLINE_READ_S"),
            deadline_write_s=_positive(os.getenv("DEADLINE_WRITE_S", "5.0"), "DEADLINE_WRITE_S"),
            retry_max_attempts=_bounded_int(os.getenv("RETRY_MAX_ATTEMPTS", "3"), 1, 5),
            retry_backoff_base_s=_positive(
                os.getenv("RETRY_BACKOFF_BASE_S", "0.05"), "RETRY_BACKOFF_BASE_S"
            ),
            retry_backoff_cap_s=_positive(
                os.getenv("RETRY_BACKOFF_CAP_S", "1.0"), "RETRY_BACKOFF_CAP_S"
            ),
            reconcile_grace_s=_positive(
                os.getenv("RECONCILE_GRACE_S", "10.0"), "RECONCILE_GRACE_S"
            ),
        )


def _positive(raw: str, name: str) -> float:
    value = float(raw)
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _bounded_int(raw: str, low: int, high: int) -> int:
    value = int(raw)
    if not low <= value <= high:
        raise ValueError(f"RETRY_MAX_ATTEMPTS must be between {low} and {high}")
    return value
