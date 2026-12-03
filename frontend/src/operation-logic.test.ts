import { describe, expect, test } from "vitest";
import {
  canReconcile, operationName, operationStateNames, retryCount, toUnknownOutcome, UnknownOutcomeError,
} from "./operation-logic";
import type { OperationOut } from "./types";

const unknownBody = {
  status: "unknown_outcome", operation: "dataset.ingest", operation_id: "op-1", operation_key: "ingest-1",
  attempts: 3, reconcile: "/api/v1/operations/op-1/reconcile", message: "The outcome is unknown.", request_id: "r-1",
};

const operation: OperationOut = {
  id: "op-1", operation: "dataset.ingest", operation_key: "ingest-1", resource: "dataset", state: "unknown_outcome",
  attempts: [{ attempt: 1, error: "OperationTimeout", backoff_s: 0.02 }, { attempt: 2, error: "OperationTimeout", backoff_s: null }],
  reference: null, created_at: "2026-01-01T00:00:00Z", resolved_at: null, reconcilable: true,
};

describe("unknown outcome mapping", () => {
  test("a 202 unknown_outcome body is read as unknown, with its operation key", () => {
    const detail = toUnknownOutcome(202, unknownBody);
    expect(detail).not.toBeNull();
    expect(detail?.operation_key).toBe("ingest-1");
    expect(detail?.operation_id).toBe("op-1");
  });

  test("ordinary successes and errors are never read as unknown", () => {
    expect(toUnknownOutcome(201, { id: "d1" })).toBeNull();
    expect(toUnknownOutcome(200, unknownBody)).toBeNull();
    expect(toUnknownOutcome(202, { status: "accepted" })).toBeNull();
    expect(toUnknownOutcome(409, unknownBody)).toBeNull();
    expect(toUnknownOutcome(202, null)).toBeNull();
  });

  test("the thrown error carries the detail and is not a success value", () => {
    const detail = toUnknownOutcome(202, unknownBody);
    if (!detail) throw new Error("expected an unknown outcome");
    const error = new UnknownOutcomeError(detail);
    expect(error).toBeInstanceOf(Error);
    expect(error.message).toBe("Outcome unknown");
    expect(error.detail.operation_key).toBe("ingest-1");
  });
});

describe("operation states", () => {
  test("unknown outcome is labelled as unknown, never as success or failure", () => {
    const label = operationStateNames.unknown_outcome.toLowerCase();
    expect(label).toContain("unknown");
    expect(label).not.toContain("success");
    expect(label).not.toContain("fail");
    expect(operationStateNames.unknown_outcome).not.toBe(operationStateNames.completed);
  });

  test("only an unknown outcome can be reconciled", () => {
    expect(canReconcile(operation)).toBe(true);
    expect(canReconcile({ ...operation, state: "applied" })).toBe(false);
    expect(canReconcile({ ...operation, state: "completed" })).toBe(false);
    expect(canReconcile({ ...operation, state: "not_applied" })).toBe(false);
  });

  test("retries are the failed attempts recorded on the operation", () => {
    expect(retryCount(operation)).toBe(2);
    expect(retryCount({ ...operation, attempts: [] })).toBe(0);
  });

  test("operation names are readable and unknown names pass through", () => {
    expect(operationName("certificate.generate")).toBe("Dispose dataset");
    expect(operationName("made.up")).toBe("made.up");
  });
});
