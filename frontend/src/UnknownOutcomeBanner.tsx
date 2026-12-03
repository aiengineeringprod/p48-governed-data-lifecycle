import { useState } from "react";
import { CircleHelp } from "lucide-react";
import OperationStateChip from "./OperationState";
import { operationName } from "./operation-logic";
import type { Api } from "./LifecyclePage";
import type { OperationOut, UnknownOutcomeDetail } from "./types";

/**
 * Shown after a write whose outcome is unknown. It never says the change succeeded or failed.
 * The user reconciles the operation, which checks for the change under its key.
 */
export default function UnknownOutcomeBanner({ detail, api, onResolved, onError }: {
  detail: UnknownOutcomeDetail;
  api: Api;
  onResolved: (operation: OperationOut) => void;
  onError: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [resolved, setResolved] = useState<OperationOut | null>(null);

  const reconcile = async () => {
    setBusy(true);
    try {
      const result = await api<OperationOut>(`/api/v1/operations/${detail.operation_id}/reconcile`, { method: "POST" });
      setResolved(result);
      onResolved(result);
    } catch (failure) {
      onError(failure instanceof Error ? failure.message : "Reconcile failed");
    } finally {
      setBusy(false);
    }
  };

  return <section className="unknown-banner" role="alert" aria-labelledby="unknown-title">
    <CircleHelp size={22} aria-hidden="true" />
    <div>
      <h2 id="unknown-title">Outcome unknown: {operationName(detail.operation)}</h2>
      <p>The server did not confirm this change in time. It may or may not have been applied. Nothing is reported as done or failed until it is reconciled.</p>
      <dl className="unknown-facts">
        <div><dt>Operation</dt><dd><code>{detail.operation_id}</code></dd></div>
        <div><dt>Idempotency key</dt><dd><code>{detail.operation_key}</code></dd></div>
        <div><dt>Attempts</dt><dd>{detail.attempts}</dd></div>
      </dl>
      {resolved
        ? <p className="unknown-resolved">Reconciled: <OperationStateChip state={resolved.state} /></p>
        : <button className="secondary" disabled={busy} onClick={() => { void reconcile(); }}>
            {busy ? "Checking..." : "Reconcile now"}
          </button>}
    </div>
  </section>;
}

