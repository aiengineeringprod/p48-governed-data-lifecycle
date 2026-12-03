"""Durable record of guarded operations that need attention.

Two kinds of row are written: unknown_outcome (a write that timed out after its retries, so it
may or may not have applied) and completed (a write that succeeded only after retries). The
unknown row is written in the same transaction as an audit event, so the evidence and the
state change commit together. Reconciliation (see service.reconcile_operation) moves a row
out of unknown_outcome.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db import Database, ExternalOperation
from ..governance.audit_chain import append_event
from ..governance.disposal_gate import POLICY_VERSION

STATE_UNKNOWN = "unknown_outcome"
STATE_COMPLETED = "completed"
STATE_APPLIED = "applied"
STATE_NOT_APPLIED = "not_applied"
STATE_MANUAL = "needs_manual_review"
OPEN_STATES = (STATE_UNKNOWN,)


class OperationLedger:
    def __init__(self, db: Database):
        self.db = db

    async def _upsert(
        self,
        session,
        *,
        operation_id: str,
        tenant_id: str,
        operation: str,
        operation_key: str,
        resource: str,
        state: str,
        attempts: list[dict[str, Any]],
        reference: str | None,
    ) -> str:
        now = datetime.now(UTC)
        statement = (
            insert(ExternalOperation)
            .values(
                id=operation_id,
                tenant_id=tenant_id,
                operation=operation,
                operation_key=operation_key,
                resource=resource,
                state=state,
                attempts=attempts,
                reference=reference,
                created_at=now,
                resolved_at=None,
            )
            .on_conflict_do_update(
                constraint="uq_operation_key",
                set_={
                    "state": state,
                    "attempts": attempts,
                    "reference": reference,
                    "resolved_at": None,
                },
            )
            .returning(ExternalOperation.id)
        )
        return (await session.execute(statement)).scalar_one()

    async def record_unknown(
        self,
        *,
        operation_id: str,
        tenant_id: str,
        operation: str,
        operation_key: str,
        resource: str,
        attempts: list[dict[str, Any]],
        actor: str,
    ) -> str:
        """Returns the stored operation id (the existing one when this key was seen before)."""
        async with self.db.sessions() as session, session.begin():
            stored = await self._upsert(
                session,
                operation_id=operation_id,
                tenant_id=tenant_id,
                operation=operation,
                operation_key=operation_key,
                resource=resource,
                state=STATE_UNKNOWN,
                attempts=attempts,
                reference=None,
            )
            await append_event(
                session,
                tenant_id=tenant_id,
                event_type="operation.unknown_outcome",
                actor=actor,
                resource=f"operation:{stored}",
                outcome=STATE_UNKNOWN,
                policy_version=POLICY_VERSION,
                payload={
                    "operation": operation,
                    "operation_key": operation_key,
                    "attempts": len(attempts),
                },
            )
            return stored

    async def record_completed(
        self,
        *,
        tenant_id: str,
        operation: str,
        operation_key: str,
        resource: str,
        attempts: list[dict[str, Any]],
    ) -> None:
        async with self.db.sessions() as session, session.begin():
            await self._upsert(
                session,
                operation_id=str(uuid4()),
                tenant_id=tenant_id,
                operation=operation,
                operation_key=operation_key,
                resource=resource,
                state=STATE_COMPLETED,
                attempts=attempts,
                reference=None,
            )

    async def recent(self, tenant_id: str, limit: int = 100) -> list[ExternalOperation]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(ExternalOperation)
                    .where(ExternalOperation.tenant_id == tenant_id)
                    .order_by(ExternalOperation.created_at.desc(), ExternalOperation.id)
                    .limit(limit)
                )
            ).scalars()
            return list(rows)

    async def get(self, session, tenant_id: str, operation_id: str) -> ExternalOperation | None:
        return (
            await session.execute(
                select(ExternalOperation).where(
                    ExternalOperation.tenant_id == tenant_id,
                    ExternalOperation.id == operation_id,
                )
            )
        ).scalar_one_or_none()
