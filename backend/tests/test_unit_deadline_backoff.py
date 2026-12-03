"""Unit tests: deadlines fire, and backoff is jittered and capped. No database."""

import asyncio
import random
import time

import pytest

from app.resilience.backoff import backoff_ceiling, jittered_backoff
from app.resilience.deadline import OperationTimeout, run_with_deadline


async def test_timeout_fires_at_the_deadline():
    async def slow():
        await asyncio.sleep(5)
        return "late"

    started = time.monotonic()
    with pytest.raises(OperationTimeout) as raised:
        await run_with_deadline("storage.read", 0.05, slow)
    elapsed = time.monotonic() - started
    assert elapsed < 1.0, "the deadline must cancel the call, not wait for it"
    assert isinstance(raised.value, TimeoutError)
    assert raised.value.operation == "storage.read" and raised.value.deadline_s == 0.05


async def test_a_call_inside_its_deadline_returns_its_value():
    async def quick():
        await asyncio.sleep(0)
        return 42

    assert await run_with_deadline("storage.read", 1.0, quick) == 42


def test_ceiling_doubles_per_attempt_and_stops_at_the_cap():
    assert backoff_ceiling(1, 0.1, 1.0) == pytest.approx(0.1)
    assert backoff_ceiling(2, 0.1, 1.0) == pytest.approx(0.2)
    assert backoff_ceiling(4, 0.1, 1.0) == pytest.approx(0.8)
    assert backoff_ceiling(5, 0.1, 1.0) == pytest.approx(1.0)
    assert backoff_ceiling(50, 0.1, 1.0) == pytest.approx(1.0)


def test_very_large_attempt_numbers_do_not_overflow():
    assert backoff_ceiling(10_000, 0.05, 2.0) == pytest.approx(2.0)


def test_every_delay_stays_within_zero_and_the_cap():
    rng = random.Random(7)
    delays = [jittered_backoff(a, base_s=0.05, cap_s=1.0, rng=rng) for a in range(1, 300)]
    assert all(0.0 <= delay <= 1.0 for delay in delays)


def test_delays_are_jittered_not_fixed_and_spread_across_the_window():
    rng = random.Random(11)
    samples = [jittered_backoff(3, base_s=0.1, cap_s=1.0, rng=rng) for _ in range(500)]
    ceiling = backoff_ceiling(3, 0.1, 1.0)  # 0.4
    assert all(0.0 <= s <= ceiling for s in samples)
    assert len({round(s, 6) for s in samples}) > 450, "delays must differ between callers"
    assert min(samples) < 0.1 * ceiling and max(samples) > 0.9 * ceiling


def test_attempt_numbers_start_at_one():
    with pytest.raises(ValueError):
        backoff_ceiling(0, 0.1, 1.0)
