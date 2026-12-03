"""ORM models and engine for the governed data lifecycle.

Raw dataset content lives only in data_items and derived_artifacts. Disposal removes those rows,
the lineage edges that point at them, and the dataset's name and purpose. What remains after
disposal is metadata only: the tombstoned dataset row, the disposal certificate and audit events.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    """A dataset moves through the lifecycle. Its stage_log is the animated timeline in the UI."""

    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_dataset_idem"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(200))
    source_name: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="active")
    label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    retention_schedule_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    disposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stage_log: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_by: Mapped[str] = mapped_column(String(80))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))


class DataItem(Base):
    """Source record. Content is personal data until the dataset is disposed."""

    __tablename__ = "data_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    declared_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    label: Mapped[str] = mapped_column(String(16))
    matched_rules: Mapped[list[str]] = mapped_column(JSONB, default=list)
    label_reason: Mapped[str] = mapped_column(String(200))


class DerivedArtifact(Base):
    """Copy computed from items: a redacted excerpt per item and one dataset digest."""

    __tablename__ = "derived_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LineageEdge(Base):
    """Directed edge in the source -> item -> derived artifact graph."""

    __tablename__ = "lineage_edges"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    from_id: Mapped[str] = mapped_column(String(80))
    to_id: Mapped[str] = mapped_column(String(80))
    relation: Mapped[str] = mapped_column(String(16))


class LegalHold(Base):
    __tablename__ = "legal_holds"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), index=True)
    reason: Mapped[str] = mapped_column(String(200))
    placed_by: Mapped[str] = mapped_column(String(80))
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    released_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RetentionScheduleVersion(Base):
    """Append-only schedule. The highest version for a tenant is in force."""

    __tablename__ = "retention_schedule_versions"

    tenant_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    rules: Mapped[dict[str, int]] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DisposalCertificate(Base):
    __tablename__ = "disposal_certificates"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_cert_idem"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), index=True)
    dataset_ref: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    receipt_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    disposed_by: Mapped[str] = mapped_column(String(80))
    disposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Tamper-evident log. Each tenant has its own hash chain: event_hash covers prev_hash."""

    __tablename__ = "audit_events"
    __table_args__ = (UniqueConstraint("tenant_id", "tenant_seq", name="uq_audit_tenant_seq"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    tenant_seq: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(80))
    resource: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(32))
    policy_version: Mapped[str] = mapped_column(String(255))
    occurred_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(String(64))
    event_hash: Mapped[str] = mapped_column(String(64))


class ExternalOperation(Base):
    """Ledger of guarded operations that need a record: unknown outcomes and retried successes.

    operation_key is the Idempotency-Key for keyed writes, or a generated key otherwise. The
    state is unknown_outcome until a reconciliation step resolves it to applied, not_applied or
    needs_manual_review. attempts lists every failed attempt and its backoff.
    """

    __tablename__ = "external_operations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "operation", "operation_key", name="uq_operation_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    operation: Mapped[str] = mapped_column(String(64))
    operation_key: Mapped[str] = mapped_column(String(128))
    resource: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(24))
    attempts: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Database:
    def __init__(self, url: str):
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def initialize(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def ready(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()


__all__ = [
    "AuditEvent",
    "Base",
    "DataItem",
    "Database",
    "Dataset",
    "DerivedArtifact",
    "DisposalCertificate",
    "ExternalOperation",
    "LegalHold",
    "LineageEdge",
    "RetentionScheduleVersion",
]
