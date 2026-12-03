"""Bounded retry loop with jittered backoff.

Only the exceptions passed in `retryable` are retried, and never beyond `attempts_allowed`.
Every retry is reported through `on_retry` so the caller can record it. Business refusals
(DomainError) are not in the retryable set, so they propagate on the first attempt.
"""

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar

from .backoff import jittered_backoff

T = TypeVar("T")


@dataclass
class AttemptRecord:
    attempt: int
    error: str
    backoff_s: float | None = None


@dataclass
class RetryOutcome:
    value: object | None = None
    succeeded: bool = False
    last_error: BaseException | None = None
    attempts: list[AttemptRecord] = field(default_factory=list)


async def retry_with_backoff(
    attempt_call: Callable[[], Awaitable[T]],
    *,
    attempts_allowed: int,
    retryable: tuple[type[BaseException], ...],
    base_s: float,
    cap_s: float,
    sleep: Callable[[float], Awaitable[None]],
    rng: random.Random | None = None,
    on_retry: Callable[[AttemptRecord], None] | None = None,
) -> RetryOutcome:
    """Runs attempt_call up to attempts_allowed times.

    Returns RetryOutcome(succeeded=True) on success. When every allowed attempt fails with a
    retryable error, returns succeeded=False and the last error. Non-retryable errors propagate.
    """
    if attempts_allowed < 1:
        raise ValueError("attempts_allowed must be at least 1")
    outcome = RetryOutcome()
    for attempt in range(1, attempts_allowed + 1):
        try:
            outcome.value = await attempt_call()
        except retryable as exc:
            outcome.last_error = exc
            record = AttemptRecord(attempt=attempt, error=type(exc).__name__)
            outcome.attempts.append(record)
            if attempt == attempts_allowed:
                break
            record.backoff_s = round(
                jittered_backoff(attempt, base_s=base_s, cap_s=cap_s, rng=rng), 4
            )
            if on_retry is not None:
                on_retry(record)
            await sleep(record.backoff_s)
            continue
        outcome.succeeded = True
        return outcome
    return outcome
