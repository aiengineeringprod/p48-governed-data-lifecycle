"""Governance rule: tamper-evident audit log, one SHA-256 hash chain per tenant.

event_hash = SHA-256(canonical JSON of every field, including prev_hash). Changing any stored
field, deleting a row, or reordering rows breaks the chain at the first affected sequence number.
Appends take a transaction-scoped advisory lock per tenant, so sequence numbers stay contiguous.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..contracts import canonical_json, sha256_text
from ..db import AuditEvent

GENESIS_HASH = "0" * 64


def event_digest(
    *,
    tenant_id: str,
    tenant_seq: int,
    event_type: str,
    actor: str,
    resource: str,
    outcome: str,
    policy_version: str,
    occurred_at: str,
    payload: dict[str, Any],
    prev_hash: str,
) -> str:
    body = canonical_json(
        {
            "tenant_id": tenant_id,
            "tenant_seq": tenant_seq,
            "event_type": event_type,
            "actor": actor,
            "resource": resource,
            "outcome": outcome,
            "policy_version": policy_version,
            "occurred_at": occurred_at,
            "payload": payload,
            "prev_hash": prev_hash,
        }
    )
    return sha256_text(body)


@dataclass(frozen=True)
class VerifyResult:
    events_checked: int
    valid: bool
    first_broken_seq: int | None
    head_hash: str


async def append_event(
    session: AsyncSession,
    *,
    tenant_id: str,
    event_type: str,
    actor: str,
    resource: str,
    outcome: str,
    policy_version: str,
    payload: dict[str, Any],
) -> AuditEvent:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant, 0))"), {"tenant": tenant_id}
    )
    head = (
        await session.execute(
            select(AuditEvent)
            .where(AuditEvent.tenant_id == tenant_id)
            .order_by(AuditEvent.tenant_seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    tenant_seq = head.tenant_seq + 1 if head else 1
    prev_hash = head.event_hash if head else GENESIS_HASH
    occurred_at = datetime.now(UTC).isoformat(timespec="microseconds")
    digest = event_digest(
        tenant_id=tenant_id,
        tenant_seq=tenant_seq,
        event_type=event_type,
        actor=actor,
        resource=resource,
        outcome=outcome,
        policy_version=policy_version,
        occurred_at=occurred_at,
        payload=payload,
        prev_hash=prev_hash,
    )
    row = AuditEvent(
        tenant_id=tenant_id,
        tenant_seq=tenant_seq,
        event_type=event_type,
        actor=actor,
        resource=resource,
        outcome=outcome,
        policy_version=policy_version,
        occurred_at=occurred_at,
        payload=payload,
        prev_hash=prev_hash,
        event_hash=digest,
    )
    session.add(row)
    await session.flush()
    return row


async def verify_chain(session: AsyncSession, tenant_id: str) -> VerifyResult:
    rows = list(
        (
            await session.execute(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == tenant_id)
                .order_by(AuditEvent.tenant_seq.asc())
            )
        ).scalars()
    )
    expected_prev = GENESIS_HASH
    expected_seq = 1
    for row in rows:
        recomputed = event_digest(
            tenant_id=row.tenant_id,
            tenant_seq=row.tenant_seq,
            event_type=row.event_type,
            actor=row.actor,
            resource=row.resource,
            outcome=row.outcome,
            policy_version=row.policy_version,
            occurred_at=row.occurred_at,
            payload=row.payload,
            prev_hash=row.prev_hash,
        )
        if (
            row.tenant_seq != expected_seq
            or row.prev_hash != expected_prev
            or recomputed != row.event_hash
        ):
            return VerifyResult(len(rows), False, row.tenant_seq, expected_prev)
        expected_prev = row.event_hash
        expected_seq += 1
    return VerifyResult(len(rows), True, None, expected_prev)
