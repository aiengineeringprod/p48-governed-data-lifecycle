"""Timeouts, bounded retries and unknown-outcome handling for external calls.

One concern per module: policy (what each operation may do), deadline (asyncio timeout),
backoff (jittered delay), retry (bounded attempts), outcome (the unknown-outcome error),
ledger (durable record of operations that need reconciliation) and guard (the composition
the service calls). See docs/architecture.md, "Timeouts, retries and unknown outcomes".
"""
