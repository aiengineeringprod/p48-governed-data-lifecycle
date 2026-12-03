export type Role = "engineer" | "governance";
export type Label = "public" | "internal" | "confidential" | "restricted";
export type Stage = "ingested" | "classified" | "retained" | "held" | "disposed";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: Role;
}

export interface ItemView {
  id: string;
  position: number;
  label: Label;
  declared_label: Label | null;
  matched_rules: string[];
  label_reason: string;
  content_sha256: string;
  excerpt: string;
  untrusted_content: boolean;
}

export interface StageEvent {
  stage: string;
  at: string;
  detail: string;
}

export interface DatasetSummary {
  id: string;
  name: string;
  purpose: string;
  source_name: string;
  status: "active" | "disposed";
  label: Label | null;
  item_count: number;
  ingested_at: string;
  retain_until: string | null;
  retention_schedule_version: number | null;
  stage: Stage;
  hold_active: boolean;
}

export interface DatasetDetail extends DatasetSummary {
  stages: StageEvent[];
  items: ItemView[];
  certificate_id: string | null;
}

export interface LineageNode {
  id: string;
  kind: "source" | "item" | "artifact";
  label: string;
  name: string;
}

export interface LineageEdge {
  from_id: string;
  to_id: string;
  relation: "ingested" | "derived";
}

export interface LineageOut {
  dataset_id: string;
  status: "active" | "disposed";
  nodes: LineageNode[];
  edges: LineageEdge[];
  completeness: { complete: boolean; missing: string[] };
}

export interface HoldOut {
  id: string;
  dataset_id: string;
  reason: string;
  placed_by: string;
  placed_at: string;
  released_at: string | null;
  released_by: string | null;
  active: boolean;
}

export interface ScheduleOut {
  version: number;
  rules: Record<string, number>;
  created_by: string | null;
  created_at: string | null;
  builtin: boolean;
}

export interface Certificate {
  id: string;
  dataset_id: string;
  dataset_ref: string;
  status: string;
  label_counts: Record<string, number>;
  items_deleted: number;
  artifacts_deleted: number;
  lineage_edges_deleted: number;
  residue_after: Record<string, number>;
  retention_schedule_version: number | null;
  retain_until: string | null;
  hold_check: string;
  evaluated_as_of: string;
  clock: "wall" | "simulated";
  policy_version: string;
  disposed_by: string;
  disposed_at: string;
  receipt_hash: string;
}

export interface DisposeOut {
  dataset: DatasetSummary;
  certificate: Certificate;
}

export interface VerifyOut {
  certificate_id: string;
  dataset_id: string;
  hash_matches: boolean;
  residue_now: Record<string, number>;
  residue_zero: boolean;
  valid: boolean;
  checked_at: string;
}

export interface SweepItem {
  dataset_id: string;
  outcome: "disposed" | "skipped" | "unknown_outcome";
  reason: string;
}

export interface SweepOut {
  evaluated_as_of: string;
  clock: "wall" | "simulated";
  disposed: number;
  skipped: number;
  unknown_outcome: number;
  results: SweepItem[];
}

export interface RuleView {
  id: string;
  label: Label;
  description: string;
  evidence: string;
}

export interface AuditEvent {
  tenant_seq: number;
  event_type: string;
  actor: string;
  resource: string;
  outcome: string;
  policy_version: string;
  occurred_at: string;
  payload: Record<string, unknown>;
  prev_hash: string;
  event_hash: string;
}

export interface AuditVerify {
  tenant_id: string;
  events_checked: number;
  valid: boolean;
  first_broken_seq: number | null;
  head_hash: string;
}

export interface TaxonomyEntry {
  category: string;
  retryable: boolean;
  http_status: number;
  meaning: string;
}

export interface ApiOperation {
  path: string;
  method: string;
  summary: string;
}

export type OperationState = "unknown_outcome" | "completed" | "applied" | "not_applied" | "needs_manual_review";

export interface OperationAttempt {
  attempt: number;
  error: string;
  backoff_s: number | null;
}

export interface OperationOut {
  id: string;
  operation: string;
  operation_key: string;
  resource: string;
  state: OperationState;
  attempts: OperationAttempt[];
  reference: string | null;
  created_at: string | null;
  resolved_at: string | null;
  reconcilable: boolean;
}

/** Body of a 202 when a write's outcome is unknown. It carries no success or failure fields. */
export interface UnknownOutcomeDetail {
  status: "unknown_outcome";
  operation: string;
  operation_id: string;
  operation_key: string;
  attempts: number;
  reconcile: string;
  message: string;
  request_id: string;
}
