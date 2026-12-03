import hmac
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Body, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .contracts import (
    CONTRACT_VERSION,
    ERROR_TAXONOMY,
    AuditEventOut,
    AuditVerifyOut,
    CertificateOut,
    ClassificationRuleOut,
    DatasetCreate,
    DatasetDetail,
    DatasetSummary,
    DisposeIn,
    DisposeOut,
    DomainError,
    ErrorResponse,
    HoldIn,
    HoldOut,
    LineageOut,
    OperationOut,
    Principal,
    ScheduleIn,
    ScheduleOut,
    SweepIn,
    SweepOut,
    TaxonomyEntry,
    UnknownOutcomeOut,
    VerifyOut,
)
from .db import Database
from .governance.classification_rules import RULES
from .resilience.outcome import UnknownOutcome
from .service import LifecycleService
from .telemetry import configure_tracing, policy_denials, tracer

logger = logging.getLogger("p48")
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)
VERSION = "1.0.0"
# Documented on every write that can end in an unknown outcome. The body never says success or failure.
UNKNOWN_OUTCOME_RESPONSE = {
    202: {
        "model": UnknownOutcomeOut,
        "description": (
            "The outcome is unknown: the write timed out after it may have taken effect, and its retries "
            "ran out. Neither success nor failure is reported. Reconcile by operation_id with "
            "POST /api/v1/operations/{operation_id}/reconcile, or resend with the same Idempotency-Key."
        ),
    }
}

SOURCE_MODULES = {
    "contracts": "contracts.py",
    "db": "db.py",
    "service": "service.py",
    "lifecycle_ingested": "lifecycle/ingested.py",
    "lifecycle_classified": "lifecycle/classified.py",
    "lifecycle_retained": "lifecycle/retained.py",
    "lifecycle_held": "lifecycle/held.py",
    "lifecycle_disposed": "lifecycle/disposed.py",
    "lifecycle_lineage": "lifecycle/lineage.py",
    "resilience_policy": "resilience/policy.py",
    "resilience_deadline": "resilience/deadline.py",
    "resilience_backoff": "resilience/backoff.py",
    "resilience_retry": "resilience/retry.py",
    "resilience_outcome": "resilience/outcome.py",
    "resilience_ledger": "resilience/ledger.py",
    "resilience_guard": "resilience/guard.py",
    "lifecycle_certificate": "lifecycle/certificate.py",
    "classification_rules": "governance/classification_rules.py",
    "redaction": "governance/redaction.py",
    "retention_schedule": "governance/retention_schedule.py",
    "legal_hold": "governance/legal_hold.py",
    "disposal_gate": "governance/disposal_gate.py",
    "residue_check": "governance/residue_check.py",
    "lineage_completeness": "governance/lineage_completeness.py",
    "audit_chain": "governance/audit_chain.py",
    "main": "main.py",
}


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key", "authentication")


Identity = Annotated[Principal, Depends(authenticate)]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$")
]


def require_governance(principal: Principal) -> Principal:
    if principal.role != "governance":
        policy_denials.labels("governance_role_required").inc()
        raise DomainError(
            403,
            "GOVERNANCE_ROLE_REQUIRED",
            "This action needs a governance credential",
            "authorization",
        )
    return principal


def governance_dependency(principal: Identity) -> Principal:
    return require_governance(principal)


Governance = Annotated[Principal, Depends(governance_dependency)]


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        app.state.settings = configured
        app.state.db = Database(configured.database_url)
        app.state.service = LifecycleService(app.state.db, configured)
        tracing = configure_tracing()
        try:
            await app.state.db.initialize()
            yield
        finally:
            await app.state.db.close()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P48 | Governed Data Lifecycle",
        version=VERSION,
        description=(
            "Classify datasets with sensitivity labels, apply versioned retention schedules, place and release "
            "legal holds, track lineage from source to derived artifact, and dispose of data with a verified "
            "certificate. Every decision is written to a per-tenant SHA-256 hash-chained audit log. The tenant "
            "comes from the X-API-Key credential, never from the body. Governance operations need a governance "
            "credential. Mutating writes take Idempotency-Key. Errors use one shape: error.code, error.message "
            "and request_id."
        ),
        lifespan=lifespan,
        responses={
            code: {"model": ErrorResponse}
            for code in (401, 403, 404, 409, 422, 423, 429, 500, 503, 504)
        },
        swagger_ui_parameters={"persistAuthorization": False},
        openapi_tags=[
            {
                "name": "Datasets",
                "description": "Ingest and classify datasets; read the lifecycle timeline and lineage.",
            },
            {
                "name": "Retention",
                "description": "Versioned retention schedules and the retention sweep.",
            },
            {"name": "Legal Holds", "description": "Holds that block disposal and sweeps."},
            {
                "name": "Disposal",
                "description": "Disposal with a verified certificate, and certificate checks.",
            },
            {"name": "Audit", "description": "Hash-chained audit events and chain verification."},
            {
                "name": "Reliability",
                "description": "Deadlines, bounded retries and unknown outcomes: list and reconcile guarded operations.",
            },
            {
                "name": "Contracts",
                "description": "Error taxonomy, contract version and classification rules.",
            },
            {"name": "Operations", "description": "Health, readiness and metrics."},
            {"name": "Knowledge", "description": "Allowlisted learning source."},
            {"name": "Session", "description": "Authenticated identity."},
        ],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(
        request: Request, status: int, code: str, message: str, category: str | None = None
    ):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message, "category": category},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message, exc.category)

    @app.exception_handler(UnknownOutcome)
    async def unknown_outcome(request: Request, exc: UnknownOutcome):
        # 202, not an error envelope: neither success nor failure is true while the outcome is unknown.
        logger.warning(
            "unknown_outcome operation=%s operation_id=%s request_id=%s",
            exc.operation,
            exc.operation_id,
            request.state.request_id,
        )
        body = UnknownOutcomeOut(
            operation=exc.operation,
            operation_id=exc.operation_id,
            operation_key=exc.operation_key,
            attempts=exc.attempts,
            reconcile=f"/api/v1/operations/{exc.operation_id}/reconcile",
            message=(
                "The outcome is unknown. The change may or may not have been applied. Reconcile by "
                "operation_id, or resend with the same Idempotency-Key. Do not use a new key."
            ),
            request_id=request.state.request_id,
        )
        return JSONResponse(status_code=202, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request input: dataset content is user data.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        logger.warning("validation_rejected request_id=%s", request.state.request_id)
        return error_response(
            request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}", "validation"
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error(
            "request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id
        )
        return error_response(
            request, 500, "INTERNAL_FAILURE", "See server logs using request_id", "internal"
        )

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": VERSION, "contract": CONTRACT_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            await request.app.state.db.ready()
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(
                503, "DATABASE_UNAVAILABLE", "Database is not ready", "dependency_unavailable"
            ) from exc
        return {"status": "ready"}

    @app.get("/api/v1/session", tags=["Session"], summary="Authenticated identity")
    async def session(principal: Identity) -> Principal:
        return principal

    @app.get(
        "/api/v1/taxonomy",
        response_model=list[TaxonomyEntry],
        tags=["Contracts"],
        summary="Normalised error taxonomy",
    )
    async def taxonomy(principal: Identity) -> list[TaxonomyEntry]:
        return [
            TaxonomyEntry(
                category=category, retryable=retryable, http_status=status, meaning=meaning
            )
            for category, (retryable, status, meaning) in ERROR_TAXONOMY.items()
        ]

    @app.get(
        "/api/v1/classification-rules",
        response_model=list[ClassificationRuleOut],
        tags=["Contracts"],
        summary="Deterministic sensitivity rules in force",
        description="Each rule names the label it assigns and the evidence it looks for. Labels are public, internal, confidential and restricted.",
    )
    async def classification_rules(principal: Identity) -> list[ClassificationRuleOut]:
        return [
            ClassificationRuleOut(
                id=rule.id, label=rule.label, description=rule.description, evidence=rule.evidence
            )
            for rule in RULES
        ]

    @app.get("/metrics", tags=["Operations"], summary="Governance-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        require_governance(principal)
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.post(
        "/api/v1/datasets",
        response_model=DatasetDetail,
        status_code=201,
        tags=["Datasets"],
        summary="Ingest, classify, derive lineage and set retention for one dataset",
        description=(
            "Runs the ingested, classified and retained stages in one transaction. Each item gets a label from the "
            "deterministic rules; a declared label can raise it but never lower it. Redacted excerpts and a digest are "
            "derived with lineage edges. Returns 201 for a new dataset and 200 when the same Idempotency-Key and payload "
            "are replayed. Returns 409 when the key is reused with a different payload. A timed-out call is retried with "
            "the same key (jittered backoff, bounded). If every retry times out, returns 202 unknown_outcome instead of "
            "success or failure."
        ),
        responses=UNKNOWN_OUTCOME_RESPONSE,
    )
    async def create_dataset(
        body: Annotated[
            DatasetCreate,
            Body(
                openapi_examples={
                    "renewal_emails": {
                        "summary": "Source export with personal and internal items",
                        "value": {
                            "name": "renewal-emails-q3",
                            "purpose": "Renewal follow-up for account team",
                            "source_name": "crm-export",
                            "items": [
                                {
                                    "content": "Contact Priya at priya.n@example.com about the renewal."
                                },
                                {
                                    "content": "Q3 roadmap: unreleased pricing tier for SMB accounts."
                                },
                                {
                                    "content": "Card on file 4111 1111 1111 1111 was declared public.",
                                    "declared_label": "public",
                                },
                            ],
                        },
                    }
                }
            ),
        ],
        request: Request,
        response: Response,
        principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> DatasetDetail:
        with tracer.start_as_current_span("lifecycle.ingest_classify_retain"):
            detail, created = await request.app.state.service.create_dataset(
                principal, body, idempotency_key, _now()
            )
        if not created:
            response.status_code = 200
        return detail

    @app.get(
        "/api/v1/datasets",
        response_model=list[DatasetSummary],
        tags=["Datasets"],
        summary="Datasets in this tenant",
    )
    async def list_datasets(request: Request, principal: Identity) -> list[DatasetSummary]:
        return await request.app.state.service.list_datasets(principal)

    @app.get(
        "/api/v1/datasets/{dataset_id}",
        response_model=DatasetDetail,
        tags=["Datasets"],
        summary="One dataset: stage timeline, labels and redacted excerpts",
    )
    async def get_dataset(dataset_id: UUID, request: Request, principal: Identity) -> DatasetDetail:
        return await request.app.state.service.get_dataset(principal, str(dataset_id))

    @app.get(
        "/api/v1/datasets/{dataset_id}/lineage",
        response_model=LineageOut,
        tags=["Datasets"],
        summary="Lineage graph from source to derived artifact, with a completeness check",
    )
    async def lineage(dataset_id: UUID, request: Request, principal: Identity) -> LineageOut:
        return await request.app.state.service.lineage(principal, str(dataset_id))

    @app.get(
        "/api/v1/operations",
        response_model=list[OperationOut],
        tags=["Reliability"],
        summary="Guarded operations that were retried or have an unknown outcome",
        description="Newest first. state unknown_outcome means reconcile it. completed means it succeeded after retries.",
    )
    async def list_operations(request: Request, principal: Identity) -> list[OperationOut]:
        return await request.app.state.service.list_operations(principal)

    @app.post(
        "/api/v1/operations/{operation_id}/reconcile",
        response_model=OperationOut,
        tags=["Reliability"],
        summary="Resolve an unknown outcome by checking its effect under the operation key",
        description=(
            "Ingest is applied when the dataset exists under its Idempotency-Key. Disposal is applied when its "
            "certificate exists under that key. A write with no effect is not_applied only after the grace window "
            "(409 RECONCILE_TOO_EARLY before then). Unkeyed writes become needs_manual_review. Resolved rows are "
            "returned unchanged."
        ),
    )
    async def reconcile_operation(
        operation_id: UUID, request: Request, principal: Identity
    ) -> OperationOut:
        return await request.app.state.service.reconcile_operation(
            principal, str(operation_id), _now()
        )

    @app.get(
        "/api/v1/retention-schedules",
        response_model=list[ScheduleOut],
        tags=["Retention"],
        summary="Retention schedule versions, newest first",
    )
    async def list_schedules(request: Request, principal: Identity) -> list[ScheduleOut]:
        return await request.app.state.service.list_schedules(principal)

    @app.post(
        "/api/v1/retention-schedules",
        response_model=ScheduleOut,
        status_code=201,
        tags=["Retention"],
        summary="Publish a new retention schedule version",
        responses=UNKNOWN_OUTCOME_RESPONSE,
        description="Sets the maximum period per label. New datasets use the newest version; existing datasets keep the version they were retained under.",
    )
    async def publish_schedule(
        body: ScheduleIn, request: Request, principal: Governance
    ) -> ScheduleOut:
        return await request.app.state.service.publish_schedule(principal, body, _now())

    @app.post(
        "/api/v1/legal-holds",
        response_model=HoldOut,
        status_code=201,
        tags=["Legal Holds"],
        summary="Place a legal hold on a dataset",
        description="One active hold per dataset. A held dataset cannot be disposed, by hand or by a sweep. Returns 409 if a hold is already active or the dataset is disposed. An unkeyed write is never retried, so a timeout returns 202 unknown_outcome.",
        responses=UNKNOWN_OUTCOME_RESPONSE,
    )
    async def place_hold(body: HoldIn, request: Request, principal: Governance) -> HoldOut:
        return await request.app.state.service.place_hold(principal, body, _now())

    @app.get(
        "/api/v1/legal-holds",
        response_model=list[HoldOut],
        tags=["Legal Holds"],
        summary="Legal holds in this tenant",
    )
    async def list_holds(request: Request, principal: Identity) -> list[HoldOut]:
        return await request.app.state.service.list_holds(principal)

    @app.post(
        "/api/v1/legal-holds/{hold_id}/release",
        response_model=HoldOut,
        tags=["Legal Holds"],
        summary="Release a legal hold (deletes nothing)",
        responses=UNKNOWN_OUTCOME_RESPONSE,
    )
    async def release_hold(hold_id: UUID, request: Request, principal: Governance) -> HoldOut:
        return await request.app.state.service.release_hold(principal, str(hold_id), _now())

    @app.post(
        "/api/v1/datasets/{dataset_id}/dispose",
        response_model=DisposeOut,
        status_code=201,
        tags=["Disposal"],
        summary="Dispose of a dataset and issue a verified certificate",
        description=(
            "Deletes derived artifacts, then lineage edges, then items, recounts residue, tombstones the dataset and "
            "writes a certificate. Returns 423 LEGAL_HOLD_ACTIVE or RETENTION_NOT_EXPIRED without deleting anything. "
            "Returns 201 when disposed and 200 when the same Idempotency-Key is replayed. Timed-out attempts are "
            "retried with the same key. If the outcome stays unknown, returns 202 unknown_outcome; reconcile it before "
            "assuming the dataset was or was not disposed."
        ),
        responses=UNKNOWN_OUTCOME_RESPONSE,
    )
    async def dispose(
        dataset_id: UUID,
        request: Request,
        response: Response,
        principal: Governance,
        idempotency_key: IdempotencyKey,
        body: DisposeIn | None = None,
    ) -> DisposeOut:
        with tracer.start_as_current_span("lifecycle.dispose"):
            result, created = await request.app.state.service.dispose(
                principal, str(dataset_id), idempotency_key, body, _now()
            )
        if not created:
            response.status_code = 200
        return result

    @app.post(
        "/api/v1/retention/sweep",
        response_model=SweepOut,
        tags=["Retention"],
        summary="Dispose of every dataset whose retention has ended, skipping held ones",
    )
    async def sweep(
        request: Request, principal: Governance, body: SweepIn | None = None
    ) -> SweepOut:
        return await request.app.state.service.sweep(principal, body, _now())

    @app.get(
        "/api/v1/disposal-certificates",
        response_model=list[CertificateOut],
        tags=["Disposal"],
        summary="Disposal certificates in this tenant",
    )
    async def list_certificates(request: Request, principal: Identity) -> list[CertificateOut]:
        return await request.app.state.service.list_certificates(principal)

    @app.get(
        "/api/v1/disposal-certificates/{certificate_id}",
        response_model=CertificateOut,
        tags=["Disposal"],
        summary="One disposal certificate",
    )
    async def get_certificate(
        certificate_id: UUID, request: Request, principal: Identity
    ) -> CertificateOut:
        return await request.app.state.service.get_certificate(principal, str(certificate_id))

    @app.get(
        "/api/v1/disposal-certificates/{certificate_id}/verify",
        response_model=VerifyOut,
        tags=["Disposal"],
        summary="Recheck the receipt hash and recount residue now",
        description="valid is true only when the stored payload still matches its receipt hash and the dataset still has zero rows in every store.",
    )
    async def verify_certificate(
        certificate_id: UUID, request: Request, principal: Identity
    ) -> VerifyOut:
        return await request.app.state.service.verify_certificate(
            principal, str(certificate_id), _now()
        )

    @app.get(
        "/api/v1/audit/events",
        response_model=list[AuditEventOut],
        tags=["Audit"],
        summary="Recent audit events for this tenant",
    )
    async def audit_events(request: Request, principal: Governance) -> list[AuditEventOut]:
        return await request.app.state.service.audit_events(principal)

    @app.get(
        "/api/v1/audit/verify",
        response_model=AuditVerifyOut,
        tags=["Audit"],
        summary="Verify the tenant's hash chain",
    )
    async def audit_verify(request: Request, principal: Governance) -> AuditVerifyOut:
        result = await request.app.state.service.audit_verify(principal)
        return AuditVerifyOut(
            tenant_id=principal.tenant_id,
            events_checked=result.events_checked,
            valid=result.valid,
            first_broken_seq=result.first_broken_seq,
            head_hash=result.head_hash,
        )

    @app.get("/api/v1/code/{module}", tags=["Knowledge"], summary="Allowlisted learning source")
    async def code(module: str, principal: Identity) -> dict[str, str]:
        if module not in SOURCE_MODULES:
            raise DomainError(
                404, "MODULE_NOT_FOUND", f"Choose one of: {', '.join(SOURCE_MODULES)}", "not_found"
            )
        path = Path(__file__).parent / SOURCE_MODULES[module]
        return {"module": f"app/{SOURCE_MODULES[module]}", "source": path.read_text()}

    return app


def _now() -> datetime:
    return datetime.now(UTC)


app = create_app()
