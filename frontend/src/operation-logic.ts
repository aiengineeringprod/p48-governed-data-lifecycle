import type { OperationOut, OperationState, UnknownOutcomeDetail } from "./types";

export const operationStateNames: Record<OperationState, string> = {
  unknown_outcome: "Unknown outcome",
  completed: "Completed after retry",
  applied: "Applied (reconciled)",
  not_applied: "Not applied (reconciled)",
  needs_manual_review: "Needs manual review",
};

export const operationNames: Record<string, string> = {
  "dataset.ingest": "Ingest dataset",
  "certificate.generate": "Dispose dataset",
  "legal_hold.place": "Place legal hold",
  "legal_hold.release": "Release legal hold",
  "retention_schedule.publish": "Publish retention schedule",
  "storage.read": "Read",
};

export function operationName(operation: string): string {
  return operationNames[operation] ?? operation;
}

/** Only an unknown outcome needs reconciling. Every other state is final or already reviewed. */
export function canReconcile(operation: OperationOut): boolean {
  return operation.state === "unknown_outcome";
}

export function retryCount(operation: OperationOut): number {
  return operation.attempts.length;
}

/** Reads a 202 body as an unknown outcome. Any other response returns null and is handled normally. */
export function toUnknownOutcome(status: number, body: unknown): UnknownOutcomeDetail | null {
  if (status !== 202 || typeof body !== "object" || body === null) return null;
  const record = body as Record<string, unknown>;
  if (record.status !== "unknown_outcome") return null;
  return {
    status: "unknown_outcome",
    operation: String(record.operation ?? ""),
    operation_id: String(record.operation_id ?? ""),
    operation_key: String(record.operation_key ?? ""),
    attempts: Number(record.attempts ?? 0),
    reconcile: String(record.reconcile ?? ""),
    message: String(record.message ?? ""),
    request_id: String(record.request_id ?? ""),
  };
}

/**
 * Thrown by the API helper for a 202 unknown outcome. Callers must show it as unknown:
 * it is neither a success result nor an error result.
 */
export class UnknownOutcomeError extends Error {
  readonly detail: UnknownOutcomeDetail;

  constructor(detail: UnknownOutcomeDetail) {
    super("Outcome unknown");
    this.name = "UnknownOutcomeError";
    this.detail = detail;
  }
}
