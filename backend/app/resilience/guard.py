"""The guard: deadline, bounded retry and unknown-outcome handling around one external call.

Outcomes of run():
- value returned: the call completed (possibly after retries; retried successes are recorded).
- DomainError: a business refusal. Never retried, never recorded as unknown.
- DomainError 503/504 on a read: the read had no effect, so the caller simply gets a retryable error.
- UnknownOutcome: a write that timed out or lost its connection after every allowed attempt. The
  operation is recorded in the ledger first, and the caller must not report success or failure.
"""

import asyncio
import functools
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Any, TypeVar
from uuid import uuid4

from sqlalchemy.exc import OperationalError, SQLAlchemyError

from ..contracts import DomainError
from ..telemetry import operation_outcomes, operation_retries
from .deadline import OperationTimeout, run_with_deadline
from .ledger import OperationLedger
from .outcome import UnknownOutcome
from .policy import OperationPolicy
from .retry import retry_with_backoff

T = TypeVar("T")
logger = logging.getLogger("p48")
RETRYABLE = (OperationTimeout, OperationalError)


class OperationGuard:
    def __init__(
        self,
        ledger: OperationLedger,
        policies: dict[str, OperationPolicy],
        *,
        backoff_base_s: float,
        backoff_cap_s: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
    ):
        self.ledger = ledger
        self.policies = policies
        self.backoff_base_s = backoff_base_s
        self.backoff_cap_s = backoff_cap_s
        self.sleep = sleep
        self.rng = rng

    async def run(
        self,
        name: str,
        *,
        tenant_id: str,
        key: str,
        resource: str,
        actor: str,
        call: Callable[[], Awaitable[T]],
    ) -> T:
        policy = self.policies[name]

        async def attempt() -> T:
            try:
                return await run_with_deadline(name, policy.deadline_s, call)
            except OperationTimeout:
                operation_outcomes.labels(name, "timeout").inc()
                raise

        def on_retry(_record: Any) -> None:
            operation_retries.labels(name).inc()

        outcome = await retry_with_backoff(
            attempt,
            attempts_allowed=policy.attempts_allowed,
            retryable=RETRYABLE,
            base_s=self.backoff_base_s,
            cap_s=self.backoff_cap_s,
            sleep=self.sleep,
            rng=self.rng,
            on_retry=on_retry,
        )
        attempts = [asdict(record) for record in outcome.attempts]
        if outcome.succeeded:
            if attempts:
                await self._record_completed(tenant_id, name, key, resource, attempts)
                operation_outcomes.labels(name, "completed").inc()
            return outcome.value  # type: ignore[return-value]

        if not policy.effect:
            # A read has no side effect, so a timeout is just a retryable dependency error.
            if isinstance(outcome.last_error, OperationTimeout):
                raise DomainError(
                    504,
                    "DEPENDENCY_TIMEOUT",
                    "A dependency did not answer within its deadline. Nothing was changed.",
                    "dependency_timeout",
                )
            raise DomainError(
                503,
                "DEPENDENCY_UNAVAILABLE",
                "A dependency is unavailable. Nothing was changed.",
                "dependency_unavailable",
            )

        operation_id = str(uuid4())
        stored_id = await self._record_unknown(
            operation_id, tenant_id, name, key, resource, attempts, actor
        )
        operation_outcomes.labels(name, "unknown_outcome").inc()
        raise UnknownOutcome(
            operation_id=stored_id,
            operation=name,
            operation_key=key,
            attempts=len(attempts),
        )

    async def _record_completed(self, tenant_id, name, key, resource, attempts) -> None:
        try:
            await self.ledger.record_completed(
                tenant_id=tenant_id,
                operation=name,
                operation_key=key,
                resource=resource,
                attempts=attempts,
            )
        except (SQLAlchemyError, OSError, TimeoutError):
            logger.error("ledger_write_failed operation=%s state=completed", name)

    async def _record_unknown(self, operation_id, tenant_id, name, key, resource, attempts, actor):
        try:
            return await self.ledger.record_unknown(
                operation_id=operation_id,
                tenant_id=tenant_id,
                operation=name,
                operation_key=key,
                resource=resource,
                attempts=attempts,
                actor=actor,
            )
        except (SQLAlchemyError, OSError, TimeoutError):
            # The database is the thing that failed. The response still carries the key, and
            # the id returned here is the best available reference.
            logger.error("ledger_write_failed operation=%s state=unknown_outcome", name)
            return operation_id


def guarded(name: str, *, resource: str = "tenant"):
    """Runs a service method through the guard. The first positional argument is the principal.

    Used for reads (no key needed) and for unkeyed writes, which get a generated operation key.
    Keyed writes call the guard directly because the key comes from the request.
    """

    def decorate(method: Callable[..., Awaitable[T]]):
        @functools.wraps(method)
        async def wrapper(self, principal, *args, **kwargs):
            return await self.guard.run(
                name,
                tenant_id=principal.tenant_id,
                key=f"{name}-{uuid4()}",
                resource=resource,
                actor=principal.caller_id,
                call=lambda: method(self, principal, *args, **kwargs),
            )

        return wrapper

    return decorate
