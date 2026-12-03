"""Versioned request, response and error contracts for P48 (governed data lifecycle).

Tenant identity is never accepted from a request body. Every request model forbids extra fields,
so a body that tries to smuggle tenant_id or role is rejected with a validation error.
"""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CONTRACT_VERSION = "p48.v1"

Label = Literal["public", "internal", "confidential", "restricted"]
LABELS: tuple[Label, ...] = ("public", "internal", "confidential", "restricted")
# Higher rank = more sensitive. A dataset carries the highest rank of its items.
LABEL_RANK: dict[str, int] = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
Role = Literal["engineer", "governance"]
DatasetStatus = Literal["active", "disposed"]
Clock = Literal["wall", "simulated"]
Stage = Literal["ingested", "classified", "retained", "held", "disposed"]

# category -> (retryable, HTTP status, meaning). Covers the PRD's error taxonomy.
ERROR_TAXONOMY: dict[str, tuple[bool, int, str]] = {
    "validation": (False, 422, "The request shape or a policy input is invalid. Fix and resend."),
    "authentication": (False, 401, "No valid X-API-Key was presented."),
    "authorization": (False, 403, "The credential's role or tenant does not allow this action."),
    "not_found": (False, 404, "The resource does not exist inside this tenant."),
    "conflict": (
        False,
        409,
        "Idempotency key reused with a different payload, or a lifecycle state conflict.",
    ),
    "policy_denied": (
        False,
        423,
        "A governance rule blocks the action, such as a legal hold or an unexpired retention period.",
    ),
    "rate_limit": (True, 429, "Capacity is exhausted. Retry later with backoff."),
    "dependency_unavailable": (True, 503, "A dependency is unavailable. Nothing was changed."),
    "dependency_timeout": (
        True,
        504,
        "A read did not finish inside its deadline. Nothing was changed. Retry with backoff.",
    ),
    "unknown_outcome": (
        False,
        202,
        "A write timed out after it may have taken effect. Neither success nor failure is "
        "reported. Reconcile by operation_id, or resend with the same Idempotency-Key.",
    ),
    "internal": (False, 500, "Unexpected local failure. See logs by request_id."),
}


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(min_length=1, max_length=80)
    caller_id: str = Field(min_length=1, max_length=80)
    role: Role


class ErrorInfo(BaseModel):
    code: str
    message: str
    category: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorInfo
    request_id: str


class TaxonomyEntry(BaseModel):
    category: str
    retryable: bool
    http_status: int
    meaning: str


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str, category: str = "validation"):
        self.status = status
        self.code = code
        self.message = message
        self.category = category
        super().__init__(f"{category}:{code}")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ---------- Requests ----------


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(
        min_length=1,
        max_length=2000,
        description="Untrusted source text. Classified and stored as data, never executed.",
        examples=["Contact Priya at priya.n@example.com about the renewal."],
    )
    declared_label: Label | None = Field(
        default=None,
        description="Optional label from the source system. It can raise the label, never lower it.",
    )


class DatasetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=3, max_length=120, examples=["renewal-emails-q3"])
    purpose: str = Field(
        min_length=5, max_length=200, examples=["Renewal follow-up for account team"]
    )
    source_name: str = Field(
        min_length=3,
        max_length=80,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
        examples=["crm-export"],
        description="Lower-case identifier of the source system. It becomes the lineage root.",
    )
    items: list[ItemIn] = Field(min_length=1, max_length=50)

    def fingerprint(self) -> str:
        return sha256_text(canonical_json(self.model_dump(mode="json")))


class ScheduleIn(BaseModel):
    """A new retention schedule version: maximum age in days per sensitivity label."""

    model_config = ConfigDict(extra="forbid")

    rules: dict[Label, Annotated[int, Field(ge=1, le=3650)]] = Field(
        description="Days to retain a dataset per label. All four labels are required.",
        examples=[{"public": 1825, "internal": 1095, "confidential": 730, "restricted": 365}],
    )


class HoldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=36, max_length=36)
    reason: str = Field(min_length=5, max_length=200, examples=["Regulator request REQ-2026-17"])


class DisposeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime | None = Field(
        default=None,
        description="Lab-only simulated evaluation date. Requires ALLOW_SIMULATED_CLOCK=true.",
    )


class SweepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime | None = Field(
        default=None,
        description="Lab-only simulated evaluation date. Requires ALLOW_SIMULATED_CLOCK=true.",
    )


# ---------- Responses ----------


class ItemOut(BaseModel):
    id: str
    position: int
    label: Label
    declared_label: Label | None
    matched_rules: list[str]
    label_reason: str
    content_sha256: str
    excerpt: str = Field(
        description="Redacted and truncated preview. The full text is not returned."
    )
    untrusted_content: bool = True


class DatasetSummary(BaseModel):
    id: str
    name: str
    purpose: str
    source_name: str
    status: DatasetStatus
    label: Label | None
    item_count: int
    ingested_at: datetime
    retain_until: datetime | None
    retention_schedule_version: int | None
    stage: Stage
    hold_active: bool


class StageEvent(BaseModel):
    stage: str
    at: datetime
    detail: str


class DatasetDetail(DatasetSummary):
    stages: list[StageEvent]
    items: list[ItemOut]
    certificate_id: str | None = None


class LineageNode(BaseModel):
    id: str
    kind: Literal["source", "item", "artifact"]
    label: str
    name: str


class LineageEdge(BaseModel):
    from_id: str
    to_id: str
    relation: Literal["ingested", "derived"]


class Completeness(BaseModel):
    complete: bool
    missing: list[str]


class LineageOut(BaseModel):
    dataset_id: str
    status: DatasetStatus
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    completeness: Completeness


class HoldOut(BaseModel):
    id: str
    dataset_id: str
    reason: str
    placed_by: str
    placed_at: datetime
    released_at: datetime | None
    released_by: str | None
    active: bool


class ScheduleOut(BaseModel):
    version: int
    rules: dict[str, int]
    created_by: str | None
    created_at: datetime | None
    builtin: bool = False


class ClassificationRuleOut(BaseModel):
    id: str
    label: Label
    description: str
    evidence: str


class CertificateOut(BaseModel):
    id: str
    dataset_id: str
    dataset_ref: str
    status: str
    label_counts: dict[str, int]
    items_deleted: int
    artifacts_deleted: int
    lineage_edges_deleted: int
    residue_after: dict[str, int]
    retention_schedule_version: int
    retain_until: datetime | None
    hold_check: str
    evaluated_as_of: datetime
    clock: Clock
    policy_version: str
    disposed_by: str
    disposed_at: datetime
    receipt_hash: str


class DisposeOut(BaseModel):
    dataset: DatasetSummary
    certificate: CertificateOut


class BlockedOut(BaseModel):
    dataset_id: str
    decision: str
    reason: str


class SweepItem(BaseModel):
    dataset_id: str
    outcome: Literal["disposed", "skipped", "unknown_outcome"]
    reason: str


class SweepOut(BaseModel):
    evaluated_as_of: datetime
    clock: Clock
    disposed: int
    skipped: int
    unknown_outcome: int = 0
    results: list[SweepItem]


class VerifyOut(BaseModel):
    certificate_id: str
    dataset_id: str
    hash_matches: bool
    residue_now: dict[str, int]
    residue_zero: bool
    valid: bool
    checked_at: datetime


class AuditEventOut(BaseModel):
    tenant_seq: int
    event_type: str
    actor: str
    resource: str
    outcome: str
    policy_version: str
    occurred_at: str
    payload: dict[str, Any]
    prev_hash: str
    event_hash: str


class AuditVerifyOut(BaseModel):
    tenant_id: str
    events_checked: int
    valid: bool
    first_broken_seq: int | None
    head_hash: str


OperationState = Literal[
    "unknown_outcome", "completed", "applied", "not_applied", "needs_manual_review"
]


class AttemptOut(BaseModel):
    attempt: int
    error: str
    backoff_s: float | None = None


class OperationOut(BaseModel):
    id: str
    operation: str
    operation_key: str
    resource: str
    state: OperationState
    attempts: list[AttemptOut]
    reference: str | None
    created_at: datetime | None
    resolved_at: datetime | None
    reconcilable: bool


class UnknownOutcomeOut(BaseModel):
    """Body of the 202 returned when a write's outcome is unknown. It never says success or failure."""

    status: Literal["unknown_outcome"] = "unknown_outcome"
    operation: str
    operation_id: str
    operation_key: str
    attempts: int
    reconcile: str
    message: str
    request_id: str
