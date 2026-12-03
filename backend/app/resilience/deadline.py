"""Enforces a per-operation deadline with asyncio.timeout.

A deadline that fires cancels the awaited coroutine. For a write, the cancellation may land
after the database commit, which is why the caller must treat a timeout on a write as an
unknown outcome rather than a failure.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class OperationTimeout(TimeoutError):
    """The operation did not finish inside its deadline."""

    def __init__(self, operation: str, deadline_s: float):
        self.operation = operation
        self.deadline_s = deadline_s
        super().__init__(f"{operation} exceeded its {deadline_s:g}s deadline")


async def run_with_deadline(
    operation: str, deadline_s: float, call: Callable[[], Awaitable[T]]
) -> T:
    try:
        async with asyncio.timeout(deadline_s):
            return await call()
    except TimeoutError as exc:
        raise OperationTimeout(operation, deadline_s) from exc
