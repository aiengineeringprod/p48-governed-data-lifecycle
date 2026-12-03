"""Orchestration for the governed data lifecycle.

Every public method runs in one database transaction. Refusals are written to the audit chain
before the error is raised, so a blocked disposal is evidence too. The lifecycle stages do the
work; the governance rules decide; this module only sequences them and enforces tenant scope.
"""

import functools
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select

from .config import Settings
from .contracts import (
    AttemptOut,
    AuditEventOut,
    CertificateOut,
    Clock,
    Completeness,
    DatasetCreate,
    DatasetDetail,
    DatasetSummary,
    DisposeIn,
    DisposeOut,
    DomainError,
    HoldIn,
    HoldOut,
    ItemOut,
    LineageNode,
    LineageOut,
    OperationOut,
    Principal,
    ScheduleIn,
    ScheduleOut,
    Stage,
    StageEvent,
    SweepIn,
    SweepItem,
    SweepOut,
    VerifyOut,
)
from .contracts import (
    LineageEdge as LineageEdgeOut,
)
from .db import (
    AuditEvent,
    Database,
    DataItem,
    Dataset,
    DerivedArtifact,
    DisposalCertificate,
    ExternalOperation,
    LegalHold,
    LineageEdge,
    RetentionScheduleVersion,
)
from .governance.audit_chain import append_event, verify_chain
from .governance.disposal_gate import POLICY_VERSION, GateDecision, evaluate_disposal
from .governance.legal_hold import placement_error, release_error
from .governance.lineage_completeness import check_lineage
from .governance.redaction import excerpt
from .governance.residue_check import is_clear, residue_counts
from .governance.retention_schedule import (
    BUILTIN_VERSION,
    DEFAULT_RULES,
    missing_labels,
    out_of_range_labels,
)
from .lifecycle import classified, disposed, held, ingested, lineage, retained
from .lifecycle.certificate import dataset_ref, receipt_hash
from .resilience.guard import OperationGuard, guarded
from .resilience.ledger import (
    STATE_APPLIED,
    STATE_MANUAL,
    STATE_NOT_APPLIED,
    STATE_UNKNOWN,
    OperationLedger,
)
from .resilience.outcome import UnknownOutcome
from .resilience.policy import build_policies
from .telemetry import audit_events, policy_denials, stage_transitions


def current_stage(dataset: Dataset, hold_active: bool) -> Stage:
    """Where a dataset stands on the ingested -> classified -> retained -> held|disposed path."""
    if dataset.status == "disposed":
        return "disposed"
    if hold_active:
        return "held"
    if dataset.retain_until is not None:
        return "retained"
    if dataset.label is not None:
        return "classified"
    return "ingested"


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class LifecycleService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self.ledger = OperationLedger(db)
        self.guard = OperationGuard(
            self.ledger,
            build_policies(settings),
            backoff_base_s=settings.retry_backoff_base_s,
            backoff_cap_s=settings.retry_backoff_cap_s,
        )

    # ---------- helpers ----------

    def _clock(self, requested: datetime | None, now: datetime) -> tuple[datetime, Clock]:
        if requested is None:
            return now, "wall"
        if not self.settings.allow_simulated_clock:
            raise DomainError(
                422,
                "SIMULATED_CLOCK_DISABLED",
                "Simulated evaluation dates are disabled in this deployment",
                "validation",
            )
        return _utc(requested), "simulated"

    async def _schedule(self, session, tenant_id: str) -> tuple[int, dict[str, int]]:
        row = (
            await session.execute(
                select(RetentionScheduleVersion)
                .where(RetentionScheduleVersion.tenant_id == tenant_id)
                .order_by(RetentionScheduleVersion.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return BUILTIN_VERSION, dict(DEFAULT_RULES)
        return row.version, dict(row.rules)

    async def _dataset(self, session, principal: Principal, dataset_id: str, *, lock: bool = False):
        statement = select(Dataset).where(
            Dataset.tenant_id == principal.tenant_id, Dataset.id == dataset_id
        )
        if lock:
            statement = statement.with_for_update()
        row = (await session.execute(statement)).scalar_one_or_none()
        if row is None:
            raise DomainError(
                404, "DATASET_NOT_FOUND", "No dataset with that id in this tenant", "not_found"
            )
        return row

    async def _active_hold(self, session, tenant_id: str, dataset_id: str) -> LegalHold | None:
        return (
            await session.execute(
                select(LegalHold).where(
                    LegalHold.tenant_id == tenant_id,
                    LegalHold.dataset_id == dataset_id,
                    LegalHold.released_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def _audit(
        self,
        session,
        principal: Principal,
        *,
        event_type: str,
        resource: str,
        outcome: str,
        payload: dict,
    ) -> None:
        audit_events.labels(event_type).inc()
        await append_event(
            session,
            tenant_id=principal.tenant_id,
            event_type=event_type,
            actor=principal.caller_id,
            resource=resource,
            outcome=outcome,
            policy_version=POLICY_VERSION,
            payload=payload,
        )

    @staticmethod
    def _summary(dataset: Dataset, hold_active: bool) -> DatasetSummary:
        return DatasetSummary(
            id=dataset.id,
            name=dataset.name,
            purpose=dataset.purpose,
            source_name=dataset.source_name,
            status=dataset.status,
            label=dataset.label,
            item_count=dataset.item_count,
            ingested_at=dataset.ingested_at,
            retain_until=dataset.retain_until,
            retention_schedule_version=dataset.retention_schedule_version,
            stage=current_stage(dataset, hold_active),
            hold_active=hold_active,
        )

    async def _detail(self, session, dataset: Dataset) -> DatasetDetail:
        hold = await self._active_hold(session, dataset.tenant_id, dataset.id)
        items = (
            await session.execute(
                select(DataItem)
                .where(DataItem.dataset_id == dataset.id)
                .order_by(DataItem.position)
            )
        ).scalars()
        certificate_id = (
            await session.execute(
                select(DisposalCertificate.id).where(DisposalCertificate.dataset_id == dataset.id)
            )
        ).scalar_one_or_none()
        summary = self._summary(dataset, hold is not None)
        return DatasetDetail(
            **summary.model_dump(),
            stages=[StageEvent(**entry) for entry in (dataset.stage_log or [])],
            items=[
                ItemOut(
                    id=item.id,
                    position=item.position,
                    label=item.label,
                    declared_label=item.declared_label,
                    matched_rules=list(item.matched_rules or []),
                    label_reason=item.label_reason,
                    content_sha256=item.content_sha256,
                    excerpt=excerpt(item.content),
                )
                for item in items
            ],
            certificate_id=certificate_id,
        )

    @staticmethod
    def _hold_out(hold: LegalHold) -> HoldOut:
        return HoldOut(
            id=hold.id,
            dataset_id=hold.dataset_id,
            reason=hold.reason,
            placed_by=hold.placed_by,
            placed_at=hold.placed_at,
            released_at=hold.released_at,
            released_by=hold.released_by,
            active=hold.released_at is None,
        )

    @staticmethod
    def _operation_out(row: ExternalOperation) -> OperationOut:
        return OperationOut(
            id=row.id,
            operation=row.operation,
            operation_key=row.operation_key,
            resource=row.resource,
            state=row.state,
            attempts=[AttemptOut(**attempt) for attempt in (row.attempts or [])],
            reference=row.reference,
            created_at=row.created_at,
            resolved_at=row.resolved_at,
            reconcilable=row.state == STATE_UNKNOWN,
        )

    @staticmethod
    def _certificate_out(certificate: DisposalCertificate) -> CertificateOut:
        return CertificateOut(
            **{
                **certificate.payload,
                "id": certificate.id,
                "receipt_hash": certificate.receipt_hash,
            }
        )

    # ---------- memory of datasets ----------

    async def create_dataset(
        self, principal: Principal, body: DatasetCreate, idempotency_key: str, now: datetime
    ) -> tuple[DatasetDetail, bool]:
        # Keyed by Idempotency-Key, so a retry after a timeout replays the same dataset.
        return await self.guard.run(
            "dataset.ingest",
            tenant_id=principal.tenant_id,
            key=idempotency_key,
            resource="dataset",
            actor=principal.caller_id,
            call=lambda: self._create_dataset_tx(principal, body, idempotency_key, now),
        )

    async def _create_dataset_tx(
        self, principal: Principal, body: DatasetCreate, idempotency_key: str, now: datetime
    ) -> tuple[DatasetDetail, bool]:
        fingerprint = body.fingerprint()
        async with self.db.sessions() as session, session.begin():
            existing = (
                await session.execute(
                    select(Dataset).where(
                        Dataset.tenant_id == principal.tenant_id,
                        Dataset.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing.fingerprint != fingerprint:
                    raise DomainError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "This Idempotency-Key was used with a different payload",
                        "conflict",
                    )
                return await self._detail(session, existing), False

            dataset, items = ingested.ingest(
                dataset_id=str(uuid4()),
                principal=principal,
                body=body,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                now=now,
            )
            session.add(dataset)
            session.add_all(items)
            await session.flush()

            classified.classify(dataset, items, now)
            stage_transitions.labels("classified", "completed").inc()
            artifacts, edges = lineage.derive(dataset, items)
            report = check_lineage(
                source_id=lineage.source_node(dataset),
                item_ids=[item.id for item in items],
                artifact_ids=[artifact.id for artifact in artifacts],
                edges=[(edge.from_id, edge.to_id, edge.relation) for edge in edges],
            )
            if not report.complete:
                raise DomainError(
                    500, "LINEAGE_INCOMPLETE", "; ".join(report.missing[:3]), "internal"
                )
            session.add_all(artifacts)
            session.add_all(edges)

            version, rules = await self._schedule(session, principal.tenant_id)
            retained.retain(dataset, items, schedule_version=version, rules=rules, now=now)
            await session.flush()

            resource = f"dataset:{dataset.id}"
            await self._audit(
                session,
                principal,
                event_type="dataset.ingested",
                resource=resource,
                outcome="completed",
                payload={"items": len(items), "source_name": body.source_name},
            )
            await self._audit(
                session,
                principal,
                event_type="dataset.classified",
                resource=resource,
                outcome="completed",
                payload={"dataset_label": dataset.label},
            )
            await self._audit(
                session,
                principal,
                event_type="dataset.retained",
                resource=resource,
                outcome="completed",
                payload={
                    "retention_schedule_version": version,
                    "retain_until": dataset.retain_until.isoformat(),
                    "derived_artifacts": len(artifacts),
                    "lineage_complete": True,
                },
            )
            return await self._detail(session, dataset), True

    @guarded("storage.read")
    async def list_datasets(self, principal: Principal) -> list[DatasetSummary]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(Dataset)
                    .where(Dataset.tenant_id == principal.tenant_id)
                    .order_by(Dataset.ingested_at.desc(), Dataset.id)
                    .limit(100)
                )
            ).scalars()
            datasets = list(rows)
            held_ids = set(
                (
                    await session.execute(
                        select(LegalHold.dataset_id).where(
                            LegalHold.tenant_id == principal.tenant_id,
                            LegalHold.released_at.is_(None),
                        )
                    )
                ).scalars()
            )
            return [self._summary(row, row.id in held_ids) for row in datasets]

    @guarded("storage.read")
    async def get_dataset(self, principal: Principal, dataset_id: str) -> DatasetDetail:
        async with self.db.sessions() as session:
            dataset = await self._dataset(session, principal, dataset_id)
            return await self._detail(session, dataset)

    @guarded("storage.read")
    async def lineage(self, principal: Principal, dataset_id: str) -> LineageOut:
        async with self.db.sessions() as session:
            dataset = await self._dataset(session, principal, dataset_id)
            items = list(
                (
                    await session.execute(
                        select(DataItem)
                        .where(DataItem.dataset_id == dataset.id)
                        .order_by(DataItem.position)
                    )
                ).scalars()
            )
            artifacts = list(
                (
                    await session.execute(
                        select(DerivedArtifact).where(DerivedArtifact.dataset_id == dataset.id)
                    )
                ).scalars()
            )
            edges = list(
                (
                    await session.execute(
                        select(LineageEdge).where(LineageEdge.dataset_id == dataset.id)
                    )
                ).scalars()
            )
        source = lineage.source_node(dataset)
        nodes = [LineageNode(id=source, kind="source", label="source", name=dataset.source_name)]
        nodes += [
            LineageNode(
                id=f"item:{item.id}",
                kind="item",
                label=item.label,
                name=f"item {item.position + 1}",
            )
            for item in items
        ]
        nodes += [
            LineageNode(
                id=f"artifact:{artifact.id}",
                kind="artifact",
                label=artifact.label,
                name=artifact.kind,
            )
            for artifact in artifacts
        ]
        report = check_lineage(
            source_id=source,
            item_ids=[item.id for item in items],
            artifact_ids=[artifact.id for artifact in artifacts],
            edges=[(edge.from_id, edge.to_id, edge.relation) for edge in edges],
        )
        return LineageOut(
            dataset_id=dataset.id,
            status=dataset.status,
            nodes=nodes,
            edges=[
                LineageEdgeOut(from_id=e.from_id, to_id=e.to_id, relation=e.relation) for e in edges
            ],
            completeness=Completeness(complete=report.complete, missing=report.missing),
        )

    # ---------- holds ----------

    @guarded("legal_hold.place")
    async def place_hold(self, principal: Principal, body: HoldIn, now: datetime) -> HoldOut:
        refusal: tuple[str, str] | None = None
        out: HoldOut | None = None
        async with self.db.sessions() as session, session.begin():
            dataset = await self._dataset(session, principal, body.dataset_id, lock=True)
            active = await self._active_hold(session, principal.tenant_id, dataset.id)
            refusal = placement_error(
                disposed=dataset.status == "disposed", active_hold_exists=active is not None
            )
            resource = f"dataset:{dataset.id}"
            if refusal is not None:
                await self._audit(
                    session,
                    principal,
                    event_type="legal_hold.refused",
                    resource=resource,
                    outcome=refusal[0],
                    payload={"dataset_ref": dataset_ref(principal.tenant_id, dataset.id)},
                )
            else:
                hold = held.place(dataset, principal, body, now)
                session.add(hold)
                await session.flush()
                await self._audit(
                    session,
                    principal,
                    event_type="legal_hold.placed",
                    resource=resource,
                    outcome="placed",
                    payload={
                        "hold_id": hold.id,
                        "dataset_ref": dataset_ref(principal.tenant_id, dataset.id),
                    },
                )
                out = self._hold_out(hold)
        if refusal is not None:
            raise DomainError(409, refusal[0], refusal[1], "conflict")
        assert out is not None
        return out

    @guarded("legal_hold.release")
    async def release_hold(self, principal: Principal, hold_id: str, now: datetime) -> HoldOut:
        async with self.db.sessions() as session, session.begin():
            hold = (
                await session.execute(
                    select(LegalHold)
                    .where(LegalHold.tenant_id == principal.tenant_id, LegalHold.id == hold_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if hold is None:
                raise DomainError(
                    404, "HOLD_NOT_FOUND", "No legal hold with that id in this tenant", "not_found"
                )
            refusal = release_error(hold_is_active=hold.released_at is None)
            if refusal is not None:
                raise DomainError(409, refusal[0], refusal[1], "conflict")
            dataset = await self._dataset(session, principal, hold.dataset_id, lock=True)
            held.release(dataset, hold, principal, now)
            await self._audit(
                session,
                principal,
                event_type="legal_hold.released",
                resource=f"dataset:{dataset.id}",
                outcome="released",
                payload={"hold_id": hold.id, "deleted": 0},
            )
            return self._hold_out(hold)

    @guarded("storage.read")
    async def list_holds(self, principal: Principal) -> list[HoldOut]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(LegalHold)
                    .where(LegalHold.tenant_id == principal.tenant_id)
                    .order_by(LegalHold.placed_at.desc(), LegalHold.id)
                )
            ).scalars()
            return [self._hold_out(row) for row in rows]

    # ---------- retention schedule ----------

    @guarded("retention_schedule.publish")
    async def publish_schedule(
        self, principal: Principal, body: ScheduleIn, now: datetime
    ) -> ScheduleOut:
        rules = {label: int(days) for label, days in body.rules.items()}
        missing = missing_labels(rules)
        if missing:
            raise DomainError(
                422, "SCHEDULE_INCOMPLETE", f"Missing labels: {', '.join(missing)}", "validation"
            )
        out_of_range = out_of_range_labels(rules)
        if out_of_range:
            raise DomainError(
                422, "SCHEDULE_OUT_OF_RANGE", "Each period must be 1 to 3650 days", "validation"
            )
        async with self.db.sessions() as session, session.begin():
            latest = (
                await session.execute(
                    select(RetentionScheduleVersion.version)
                    .where(RetentionScheduleVersion.tenant_id == principal.tenant_id)
                    .order_by(RetentionScheduleVersion.version.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            version = (latest or BUILTIN_VERSION) + 1
            row = RetentionScheduleVersion(
                tenant_id=principal.tenant_id,
                version=version,
                rules=rules,
                created_by=principal.caller_id,
                created_at=now,
            )
            session.add(row)
            await self._audit(
                session,
                principal,
                event_type="retention_schedule.published",
                resource=f"schedule:v{version}",
                outcome="published",
                payload={"rules": rules},
            )
            return ScheduleOut(
                version=version, rules=rules, created_by=row.created_by, created_at=now
            )

    @guarded("storage.read")
    async def list_schedules(self, principal: Principal) -> list[ScheduleOut]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(RetentionScheduleVersion)
                    .where(RetentionScheduleVersion.tenant_id == principal.tenant_id)
                    .order_by(RetentionScheduleVersion.version.desc())
                )
            ).scalars()
            out = [
                ScheduleOut(
                    version=row.version,
                    rules=dict(row.rules),
                    created_by=row.created_by,
                    created_at=row.created_at,
                )
                for row in rows
            ]
        out.append(
            ScheduleOut(
                version=BUILTIN_VERSION,
                rules=dict(DEFAULT_RULES),
                created_by=None,
                created_at=None,
                builtin=True,
            )
        )
        return out

    # ---------- disposal ----------

    async def _dispose_transaction(
        self,
        principal: Principal,
        dataset_id: str,
        idempotency_key: str,
        as_of: datetime,
        clock: Clock,
        now: datetime,
    ) -> tuple[DisposalCertificate | None, GateDecision | None, bool]:
        async with self.db.sessions() as session, session.begin():
            dataset = await self._dataset(session, principal, dataset_id, lock=True)
            if dataset.status == "disposed":
                certificate = (
                    await session.execute(
                        select(DisposalCertificate).where(
                            DisposalCertificate.tenant_id == principal.tenant_id,
                            DisposalCertificate.dataset_id == dataset.id,
                        )
                    )
                ).scalar_one_or_none()
                if certificate is not None and certificate.idempotency_key == idempotency_key:
                    return certificate, None, False
                raise DomainError(
                    409, "DATASET_ALREADY_DISPOSED", "The dataset is already disposed", "conflict"
                )
            hold = await self._active_hold(session, principal.tenant_id, dataset.id)
            decision = evaluate_disposal(
                disposed=False,
                hold_active=hold is not None,
                retain_until_at=dataset.retain_until,
                as_of=as_of,
            )
            resource = f"dataset:{dataset.id}"
            if not decision.allowed:
                policy_denials.labels(decision.code or "blocked").inc()
                await self._audit(
                    session,
                    principal,
                    event_type="dataset.disposal_blocked",
                    resource=resource,
                    outcome=decision.code or "blocked",
                    payload={
                        "dataset_ref": dataset_ref(principal.tenant_id, dataset.id),
                        "reason": decision.reason,
                        "evaluated_as_of": as_of.isoformat(),
                        "clock": clock,
                    },
                )
                return None, decision, False
            certificate = await disposed.dispose_dataset(
                session,
                dataset=dataset,
                principal=principal,
                idempotency_key=idempotency_key,
                evaluated_as_of=as_of,
                clock=clock,
                now=now,
            )
            await self._audit(
                session,
                principal,
                event_type="dataset.disposed",
                resource=resource,
                outcome="completed",
                payload={
                    "dataset_ref": certificate.dataset_ref,
                    "receipt_hash": certificate.receipt_hash,
                    "residue_after": certificate.payload["residue_after"],
                    "clock": clock,
                },
            )
            return certificate, None, True

    async def dispose(
        self,
        principal: Principal,
        dataset_id: str,
        idempotency_key: str,
        body: DisposeIn | None,
        now: datetime,
    ) -> tuple[DisposeOut, bool]:
        as_of, clock = self._clock(body.as_of if body else None, now)
        certificate, decision, created = await self.guard.run(
            "certificate.generate",
            tenant_id=principal.tenant_id,
            key=idempotency_key,
            resource=f"dataset:{dataset_id}",
            actor=principal.caller_id,
            call=lambda: self._dispose_transaction(
                principal, dataset_id, idempotency_key, as_of, clock, now
            ),
        )
        if decision is not None:
            category = "policy_denied" if decision.status == 423 else "conflict"
            raise DomainError(
                decision.status or 409, decision.code or "BLOCKED", decision.reason, category
            )
        assert certificate is not None
        async with self.db.sessions() as session:
            dataset = await self._dataset(session, principal, dataset_id)
            summary = self._summary(dataset, False)
        return DisposeOut(dataset=summary, certificate=self._certificate_out(certificate)), created

    async def sweep(self, principal: Principal, body: SweepIn | None, now: datetime) -> SweepOut:
        as_of, clock = self._clock(body.as_of if body else None, now)
        async with self.db.sessions() as session:
            candidate_ids = list(
                (
                    await session.execute(
                        select(Dataset.id)
                        .where(
                            Dataset.tenant_id == principal.tenant_id,
                            Dataset.status == "active",
                            Dataset.retain_until.is_not(None),
                            Dataset.retain_until <= as_of,
                        )
                        .order_by(Dataset.ingested_at, Dataset.id)
                    )
                ).scalars()
            )
        results: list[SweepItem] = []
        for dataset_id in candidate_ids:
            key = f"sweep-{uuid4()}"
            try:
                certificate, decision, _ = await self.guard.run(
                    "certificate.generate",
                    tenant_id=principal.tenant_id,
                    key=key,
                    resource=f"dataset:{dataset_id}",
                    actor=principal.caller_id,
                    call=functools.partial(
                        self._dispose_transaction, principal, dataset_id, key, as_of, clock, now
                    ),
                )
            except UnknownOutcome as unknown:
                results.append(
                    SweepItem(
                        dataset_id=dataset_id,
                        outcome="unknown_outcome",
                        reason=f"Reconcile operation {unknown.operation_id}",
                    )
                )
                continue
            except DomainError as failure:
                results.append(
                    SweepItem(dataset_id=dataset_id, outcome="skipped", reason=failure.code)
                )
                continue
            if decision is not None:
                results.append(
                    SweepItem(
                        dataset_id=dataset_id, outcome="skipped", reason=decision.code or "BLOCKED"
                    )
                )
            else:
                results.append(
                    SweepItem(
                        dataset_id=dataset_id, outcome="disposed", reason="Retention ended, no hold"
                    )
                )
        disposed_count = sum(1 for item in results if item.outcome == "disposed")
        unknown_count = sum(1 for item in results if item.outcome == "unknown_outcome")
        async with self.db.sessions() as session, session.begin():
            await self._audit(
                session,
                principal,
                event_type="retention.swept",
                resource=f"tenant:{principal.tenant_id}",
                outcome="completed",
                payload={
                    "evaluated_as_of": as_of.isoformat(),
                    "clock": clock,
                    "disposed": disposed_count,
                    "skipped": len(results) - disposed_count - unknown_count,
                    "unknown_outcome": unknown_count,
                },
            )
        return SweepOut(
            evaluated_as_of=as_of,
            clock=clock,
            disposed=disposed_count,
            skipped=len(results) - disposed_count - unknown_count,
            unknown_outcome=unknown_count,
            results=results,
        )

    # ---------- certificates ----------

    @guarded("storage.read")
    async def list_certificates(self, principal: Principal) -> list[CertificateOut]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(DisposalCertificate)
                    .where(DisposalCertificate.tenant_id == principal.tenant_id)
                    .order_by(DisposalCertificate.disposed_at.desc(), DisposalCertificate.id)
                )
            ).scalars()
            return [self._certificate_out(row) for row in rows]

    @guarded("storage.read")
    async def get_certificate(self, principal: Principal, certificate_id: str) -> CertificateOut:
        async with self.db.sessions() as session:
            row = await self._certificate(session, principal, certificate_id)
            return self._certificate_out(row)

    async def _certificate(
        self, session, principal: Principal, certificate_id: str
    ) -> DisposalCertificate:
        row = (
            await session.execute(
                select(DisposalCertificate).where(
                    DisposalCertificate.tenant_id == principal.tenant_id,
                    DisposalCertificate.id == certificate_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise DomainError(
                404,
                "CERTIFICATE_NOT_FOUND",
                "No certificate with that id in this tenant",
                "not_found",
            )
        return row

    @guarded("storage.read")
    async def verify_certificate(
        self, principal: Principal, certificate_id: str, now: datetime
    ) -> VerifyOut:
        async with self.db.sessions() as session:
            row = await self._certificate(session, principal, certificate_id)
            hash_ok = receipt_hash(row.payload) == row.receipt_hash
            residue = await residue_counts(session, row.dataset_id)
        zero = is_clear(residue)
        return VerifyOut(
            certificate_id=row.id,
            dataset_id=row.dataset_id,
            hash_matches=hash_ok,
            residue_now=residue,
            residue_zero=zero,
            valid=hash_ok and zero,
            checked_at=now,
        )

    # ---------- operations ----------

    async def list_operations(self, principal: Principal) -> list[OperationOut]:
        rows = await self.ledger.recent(principal.tenant_id)
        return [self._operation_out(row) for row in rows]

    async def reconcile_operation(
        self, principal: Principal, operation_id: str, now: datetime
    ) -> OperationOut:
        """Resolves an unknown outcome by looking for its effect under the operation key.

        A keyed write is applied when its dataset or certificate exists under that key. When it
        does not exist, the write is reported not_applied only after the grace window, so a
        commit that was still in flight at the deadline has time to land. Unkeyed writes cannot
        be checked by key and are marked needs_manual_review.
        """
        async with self.db.sessions() as session, session.begin():
            row = await self.ledger.get(session, principal.tenant_id, operation_id)
            if row is None:
                raise DomainError(
                    404,
                    "OPERATION_NOT_FOUND",
                    "No operation with that id in this tenant",
                    "not_found",
                )
            if row.state != STATE_UNKNOWN:
                return self._operation_out(row)
            state, reference = await self._find_effect(session, principal.tenant_id, row)
            if state == STATE_NOT_APPLIED and _utc(now) - _utc(row.created_at) < timedelta(
                seconds=self.settings.reconcile_grace_s
            ):
                raise DomainError(
                    409,
                    "RECONCILE_TOO_EARLY",
                    "The operation is still inside its grace window. Reconcile again later.",
                    "conflict",
                )
            row.state = state
            row.reference = reference
            row.resolved_at = now
            await self._audit(
                session,
                principal,
                event_type="operation.reconciled",
                resource=f"operation:{row.id}",
                outcome=state,
                payload={"operation": row.operation, "operation_key": row.operation_key},
            )
            return self._operation_out(row)

    async def _find_effect(self, session, tenant_id: str, row: ExternalOperation):
        if row.operation == "dataset.ingest":
            dataset_id = (
                await session.execute(
                    select(Dataset.id).where(
                        Dataset.tenant_id == tenant_id, Dataset.idempotency_key == row.operation_key
                    )
                )
            ).scalar_one_or_none()
            return (STATE_APPLIED, dataset_id) if dataset_id else (STATE_NOT_APPLIED, None)
        if row.operation == "certificate.generate":
            certificate_id = (
                await session.execute(
                    select(DisposalCertificate.id).where(
                        DisposalCertificate.tenant_id == tenant_id,
                        DisposalCertificate.idempotency_key == row.operation_key,
                    )
                )
            ).scalar_one_or_none()
            return (STATE_APPLIED, certificate_id) if certificate_id else (STATE_NOT_APPLIED, None)
        return STATE_MANUAL, None

    # ---------- audit ----------

    @guarded("storage.read")
    async def audit_events(self, principal: Principal) -> list[AuditEventOut]:
        async with self.db.sessions() as session:
            rows = (
                await session.execute(
                    select(AuditEvent)
                    .where(AuditEvent.tenant_id == principal.tenant_id)
                    .order_by(AuditEvent.tenant_seq.desc())
                    .limit(100)
                )
            ).scalars()
            return [
                AuditEventOut(
                    tenant_seq=row.tenant_seq,
                    event_type=row.event_type,
                    actor=row.actor,
                    resource=row.resource,
                    outcome=row.outcome,
                    policy_version=row.policy_version,
                    occurred_at=row.occurred_at,
                    payload=row.payload,
                    prev_hash=row.prev_hash,
                    event_hash=row.event_hash,
                )
                for row in rows
            ]

    @guarded("storage.read")
    async def audit_verify(self, principal: Principal):
        async with self.db.sessions() as session:
            return await verify_chain(session, principal.tenant_id)


__all__ = ["LifecycleService", "current_stage"]
