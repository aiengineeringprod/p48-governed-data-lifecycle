// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { Api } from "./LifecyclePage";
import OperationsPanel from "./OperationsPanel";
import type { OperationOut } from "./types";

const unknown: OperationOut = {
  id: "op-1", operation: "certificate.generate", operation_key: "dispose-9", resource: "dataset:x", state: "unknown_outcome",
  attempts: [{ attempt: 1, error: "OperationTimeout", backoff_s: 0.01 }], reference: null,
  created_at: "2026-01-01T00:00:00Z", resolved_at: null, reconcilable: true,
};
const applied: OperationOut = { ...unknown, id: "op-2", state: "applied", reference: "cert-2", reconcilable: false };

afterEach(cleanup);

describe("OperationsPanel", () => {
  test("an unknown outcome renders its own state and a reconcile action", async () => {
    const api = vi.fn(async (path: string) => (path === "/api/v1/operations" ? [unknown, applied] : { ...unknown, state: "applied", reference: "cert-1" }));
    render(<OperationsPanel api={api as unknown as Api} onError={() => {}} refreshKey={0} />);
    const rows = await screen.findAllByTestId("operation-row");
    expect(rows).toHaveLength(2);
    expect(rows[0].className).toContain("op-row-unknown_outcome");
    expect(screen.getByText("Unknown outcome").closest("[data-state]")?.getAttribute("data-state")).toBe("unknown_outcome");
    expect(screen.getAllByRole("button", { name: "Reconcile" })).toHaveLength(1);
  });

  test("reconcile posts to the operation and shows the resolved state", async () => {
    const api = vi.fn(async (path: string) => (path === "/api/v1/operations" ? [unknown] : { ...unknown, state: "applied", reference: "cert-1" }));
    render(<OperationsPanel api={api as unknown as Api} onError={() => {}} refreshKey={0} />);
    fireEvent.click(await screen.findByRole("button", { name: "Reconcile" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/v1/operations/op-1/reconcile", { method: "POST" }));
    expect(await screen.findByText("Applied (reconciled)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Reconcile" })).toBeNull();
  });
});
