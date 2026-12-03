"""Per-operation deadlines and retry limits.

Each external call the service makes is named here. Reads are idempotent and may be retried
freely. Keyed writes (Idempotency-Key) are retried because replaying the same key is a no-op on
the server. Unkeyed writes are never retried: a timeout leaves their outcome unknown.
"""

from dataclasses import dataclass

from ..config import Settings


@dataclass(frozen=True)
class OperationPolicy:
    name: str
    deadline_s: float
    max_attempts: int
    idempotent: bool
    # True when the call writes. A timeout on a write may still have taken effect.
    effect: bool

    @property
    def attempts_allowed(self) -> int:
        return self.max_attempts if self.idempotent else 1


def build_policies(settings: Settings) -> dict[str, OperationPolicy]:
    read_deadline = settings.deadline_read_s
    write_deadline = settings.deadline_write_s
    attempts = settings.retry_max_attempts
    return {
        policy.name: policy
        for policy in (
            OperationPolicy("storage.read", read_deadline, attempts, True, effect=False),
            OperationPolicy("dataset.ingest", write_deadline, attempts, True, effect=True),
            OperationPolicy("certificate.generate", write_deadline, attempts, True, effect=True),
            OperationPolicy("legal_hold.place", write_deadline, 1, False, effect=True),
            OperationPolicy("legal_hold.release", write_deadline, 1, False, effect=True),
            OperationPolicy("retention_schedule.publish", write_deadline, 1, False, effect=True),
        )
    }
