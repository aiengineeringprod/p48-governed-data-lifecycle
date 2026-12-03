"""Jittered exponential backoff with a cap ("full jitter").

The ceiling doubles with each attempt and never exceeds the cap. The actual delay is drawn
uniformly from [0, ceiling], so concurrent callers that failed together do not retry together.
"""

import random

MAX_EXPONENT = 30  # keeps 2 ** attempt far from float overflow for any attempt count


def backoff_ceiling(attempt: int, base_s: float, cap_s: float) -> float:
    if attempt < 1:
        raise ValueError("attempt starts at 1")
    exponent = min(attempt - 1, MAX_EXPONENT)
    return min(cap_s, base_s * (2**exponent))


def jittered_backoff(
    attempt: int, *, base_s: float, cap_s: float, rng: random.Random | None = None
) -> float:
    """Delay before retry number `attempt` (1 = the first retry). Always within [0, cap_s]."""
    source = rng or random
    return source.uniform(0.0, backoff_ceiling(attempt, base_s, cap_s))
