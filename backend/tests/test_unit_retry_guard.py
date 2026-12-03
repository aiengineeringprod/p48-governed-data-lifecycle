"""Unit tests: retries are bounded, idempotent retries do not double-apply, and an unknown outcome
is recorded and never reported as success. The ledger is a fake here; DB tests cover the real one.
"""

import asyncio
import random

import pytest

from app.contracts import DomainError
from app.resilience.deadline import OperationTimeout
from app.resilience.guard import OperationGuard
from app.resilience.outcome import UnknownOutcome
from app.resilience.policy import OperationPolicy
from app.resilience.retry import retry_with_backoff

HANG = 5  # seconds; far beyond every test deadline, so the deadline always fires


class FakeLedger:
    def __init__(self):
        self.unknown: list[dict] = []
        self.completed: list[dict] = []

    async def record_unknown(self, **record):
        self.unknown.append(record)
        return record["operation_id"]

    async def record_completed(self, **record):
        self.completed.append(record)


async def no_sleep(_delay):
    return None


def guard_for(ledger, *, effect=True, idempotent=True, attempts=3, deadline=0.2):
    policies = {"op": OperationPolicy("op", deadline, attempts, idempotent, effect)}
    return OperationGuard(
        ledger,
        policies,
        backoff_base_s=0.001,
        backoff_cap_s=0.002,
        sleep=no_sleep,
        rng=random.Random(3),
    )


# ---------- bounded retries ----------


async def test_retries_are_bounded_and_every_attempt_is_listed():
    calls = 0
    sleeps: list[float] = []

    async def always_timeout():
        nonlocal calls
        calls += 1
        raise OperationTimeout("op", 0.1)

    async def record_sleep(delay):
        sleeps.append(delay)

    outcome = await retry_with_backoff(
        always_timeout,
        attempts_allowed=3,
        retryable=(TimeoutError,),
        base_s=0.05,
        cap_s=1.0,
        sleep=record_sleep,
        rng=random.Random(1),
    )
    assert calls == 3 and outcome.succeeded is False
    assert len(outcome.attempts) == 3
    assert len(sleeps) == 2, "no backoff after the final attempt"
    assert outcome.attempts[-1].backoff_s is None
    assert all(0.0 <= delay <= 1.0 for delay in sleeps)


async def test_a_retry_that_succeeds_stops_the_loop():
    calls = 0

    async def flaky():
        nonlocal calls
        calls += 1
        if calls < 2:
            raise OperationTimeout("op", 0.1)
        return "ok"

    outcome = await retry_with_backoff(
        flaky,
        attempts_allowed=5,
        retryable=(TimeoutError,),
        base_s=0.01,
        cap_s=0.02,
        sleep=no_sleep,
    )
    assert calls == 2 and outcome.succeeded and outcome.value == "ok"
    assert len(outcome.attempts) == 1


async def test_a_business_refusal_is_never_retried():
    calls = 0

    async def refused():
        nonlocal calls
        calls += 1
        raise DomainError(409, "CONFLICT_X", "no", "conflict")

    with pytest.raises(DomainError):
        await retry_with_backoff(
            refused,
            attempts_allowed=5,
            retryable=(TimeoutError,),
            base_s=0.01,
            cap_s=0.02,
            sleep=no_sleep,
        )
    assert calls == 1


async def test_zero_attempts_is_rejected():
    async def never():
        return None

    with pytest.raises(ValueError):
        await retry_with_backoff(
            never,
            attempts_allowed=0,
            retryable=(TimeoutError,),
            base_s=0.01,
            cap_s=0.02,
            sleep=no_sleep,
        )


# ---------- guard: idempotent retries and unknown outcomes ----------


async def test_an_unknown_outcome_is_recorded_and_never_reported_as_success():
    ledger = FakeLedger()
    guard = guard_for(ledger, idempotent=False, attempts=3)
    applied: list[str] = []

    async def write_then_lose_the_reply():
        applied.append("row")  # the write takes effect ...
        await asyncio.sleep(HANG)  # ... and the reply never arrives in time
        return "reported-success"

    with pytest.raises(UnknownOutcome) as raised:
        await guard.run(
            "op",
            tenant_id="t",
            key="key-1",
            resource="dataset:x",
            actor="a",
            call=write_then_lose_the_reply,
        )
    assert applied == ["row"], "the effect really happened, so the state is genuinely unknown"
    assert raised.value.operation_key == "key-1" and raised.value.operation == "op"
    assert len(ledger.unknown) == 1
    recorded = ledger.unknown[0]
    assert recorded["operation_key"] == "key-1" and recorded["tenant_id"] == "t"
    assert ledger.completed == [], "nothing may be recorded as completed"


async def test_an_idempotent_retry_does_not_double_apply():
    ledger = FakeLedger()
    guard = guard_for(ledger, idempotent=True, attempts=3)
    store: dict[str, str] = {}
    applied: list[str] = []
    attempt_no = 0

    async def keyed_write():
        nonlocal attempt_no
        attempt_no += 1
        if "k" in store:  # the server replays the stored result for a known key
            return store["k"]
        store["k"] = "certificate-1"
        applied.append("certificate-1")
        if attempt_no == 1:
            await asyncio.sleep(HANG)  # first reply is lost after the write committed
        return store["k"]

    value = await guard.run(
        "op", tenant_id="t", key="k", resource="dataset:x", actor="a", call=keyed_write
    )
    assert value == "certificate-1"
    assert attempt_no == 2
    assert applied == ["certificate-1"], "the retry must not apply the write a second time"
    assert len(ledger.completed) == 1, "a retried success is recorded"
    assert len(ledger.completed[0]["attempts"]) == 1
    assert ledger.unknown == []


async def test_writes_stop_retrying_at_the_bound_and_then_report_unknown():
    ledger = FakeLedger()
    guard = guard_for(ledger, idempotent=True, attempts=3)
    calls = 0

    async def always_hang():
        nonlocal calls
        calls += 1
        await asyncio.sleep(HANG)

    with pytest.raises(UnknownOutcome) as raised:
        await guard.run("op", tenant_id="t", key="k", resource="r", actor="a", call=always_hang)
    assert calls == 3 and raised.value.attempts == 3
    assert len(ledger.unknown[0]["attempts"]) == 3
    assert all("backoff_s" in attempt for attempt in ledger.unknown[0]["attempts"][:-1])


async def test_an_unkeyed_write_is_never_retried():
    ledger = FakeLedger()
    guard = guard_for(ledger, idempotent=False, attempts=3)
    calls = 0

    async def hang_once():
        nonlocal calls
        calls += 1
        await asyncio.sleep(HANG)

    with pytest.raises(UnknownOutcome):
        await guard.run("op", tenant_id="t", key="k", resource="r", actor="a", call=hang_once)
    assert calls == 1


async def test_a_read_timeout_is_a_retryable_dependency_error_and_writes_no_record():
    ledger = FakeLedger()
    guard = guard_for(ledger, effect=False, idempotent=True, attempts=3)
    calls = 0

    async def slow_read():
        nonlocal calls
        calls += 1
        await asyncio.sleep(HANG)

    with pytest.raises(DomainError) as raised:
        await guard.run("op", tenant_id="t", key="k", resource="r", actor="a", call=slow_read)
    assert raised.value.status == 504 and raised.value.code == "DEPENDENCY_TIMEOUT"
    assert raised.value.category == "dependency_timeout"
    assert calls == 3 and ledger.unknown == [] and ledger.completed == []


async def test_a_business_refusal_inside_a_write_is_not_an_unknown_outcome():
    ledger = FakeLedger()
    guard = guard_for(ledger, idempotent=True, attempts=3)

    async def refused():
        raise DomainError(423, "LEGAL_HOLD_ACTIVE", "held", "policy_denied")

    with pytest.raises(DomainError) as raised:
        await guard.run("op", tenant_id="t", key="k", resource="r", actor="a", call=refused)
    assert raised.value.code == "LEGAL_HOLD_ACTIVE"
    assert ledger.unknown == [] and ledger.completed == []
