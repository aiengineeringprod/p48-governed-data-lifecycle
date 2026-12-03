import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import OperationStateChip from "./OperationState";
import { canReconcile, operationName, retryCount } from "./operation-logic";
import type { Api } from "./LifecyclePage";
import { formatDateTime } from "./format";
import type { OperationOut } from "./types";

/** Guarded operations that were retried or still have an unknown outcome. Newest first. */
export default function OperationsPanel({ api, onError, refreshKey }: {
  api: Api;
  onError: (message: string) => void;
  refreshKey: number;
}) {
  const [operations, setOperations] = useState<OperationOut[]>([]);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setOperations(await api<OperationOut[]>("/api/v1/operations"));
    } catch (failure) {
      onError(failure instanceof Error ? failure.message : "Loading operations failed");
    } finally {
      setLoaded(true);
    }
  }, [api, onError]);

  useEffect(() => { void load(); }, [load, refreshKey]);

  const reconcile = async (operation: OperationOut) => {
    try {
      const updated = await api<OperationOut>(`/api/v1/operations/${operation.id}/reconcile`, { method: "POST" });
      setOperations((current) => current.map((row) => (row.id === updated.id ? updated : row)));
    } catch (failure) {
      onError(failure instanceof Error ? failure.message : "Reconcile failed");
    }
  };

  return <section className="card operations-panel" aria-label="Guarded operations">
    <div className="operations-head">
      <div><h2>Operations: retries and unknown outcomes</h2>
        <p className="muted">Writes that were retried, or whose outcome is still unknown. An unknown outcome is not success and not failure.</p></div>
      <button className="icon-button" aria-label="Refresh operations" onClick={() => { void load(); }}><RefreshCw size={15} /></button>
    </div>
    {loaded && operations.length === 0 && <p className="muted">No retried or unresolved operations.</p>}
    <ul className="operation-list">
      {operations.map((operation) => <li key={operation.id} className={`operation-row op-row-${operation.state}`} data-testid="operation-row">
        <div className="operation-main">
          <strong>{operationName(operation.operation)}</strong>
          <OperationStateChip state={operation.state} />
        </div>
        <small>
          {retryCount(operation)} {retryCount(operation) === 1 ? "retry" : "retries"}
          {" · key "}<code>{operation.operation_key}</code>
          {operation.reference && <> · ref <code>{operation.reference}</code></>}
          {operation.created_at && <> · {formatDateTime(operation.created_at)}</>}
        </small>
        {canReconcile(operation) && <button className="secondary" onClick={() => { void reconcile(operation); }}>Reconcile</button>}
      </li>)}
    </ul>
  </section>;
}
