import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Layers, Trash2, Upload } from "lucide-react";
import CertificateCard from "./CertificateCard";
import LifecycleTrack from "./LifecycleTrack";
import LineageGraph from "./LineageGraph";
import OperationsPanel from "./OperationsPanel";
import UnknownOutcomeBanner from "./UnknownOutcomeBanner";
import { UnknownOutcomeError } from "./operation-logic";
import { formatDate, formatDateTime, labelNames, ruleNames, stageNames } from "./format";
import { canDispose, parseItems, SAMPLE_ITEMS } from "./lifecycle-logic";
import type {
  Certificate, DatasetDetail, DatasetSummary, DisposeOut, LineageOut, OperationOut, Session, UnknownOutcomeDetail, VerifyOut,
} from "./types";

export type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

export function idempotencyKey(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Request failed";
}

export default function LifecyclePage({ api, session, onError }: {
  api: Api; session: Session; onError: (message: string) => void;
}) {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<DatasetDetail | null>(null);
  const [lineage, setLineage] = useState<LineageOut | null>(null);
  const [certificate, setCertificate] = useState<Certificate | null>(null);
  const [name, setName] = useState("renewal-emails");
  const [purpose, setPurpose] = useState("Renewal follow-up for account team");
  const [source, setSource] = useState("crm-export");
  const [items, setItems] = useState(SAMPLE_ITEMS);
  const [asOf, setAsOf] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [unknown, setUnknown] = useState<UnknownOutcomeDetail | null>(null);
  const [opsRefresh, setOpsRefresh] = useState(0);
  const governance = session.role === "governance";

  const loadList = useCallback(async () => {
    const list = await api<DatasetSummary[]>("/api/v1/datasets");
    setDatasets(list);
    return list;
  }, [api]);

  const loadDetail = useCallback(async (id: string) => {
    const [next, graph] = await Promise.all([
      api<DatasetDetail>(`/api/v1/datasets/${id}`),
      api<LineageOut>(`/api/v1/datasets/${id}/lineage`),
    ]);
    setDetail(next);
    setLineage(graph);
    setCertificate(null);
    if (next.certificate_id) {
      setCertificate(await api<Certificate>(`/api/v1/disposal-certificates/${next.certificate_id}`));
    }
  }, [api]);

  useEffect(() => {
    let disposed = false;
    loadList()
      .then((list) => { if (!disposed && list[0]) setSelected((current) => current ?? list[0].id); })
      .catch((failure: unknown) => onError(messageOf(failure)));
    return () => { disposed = true; };
  }, [loadList, onError]);

  useEffect(() => {
    if (!selected) return;
    let disposed = false;
    loadDetail(selected).catch((failure: unknown) => { if (!disposed) onError(messageOf(failure)); });
    return () => { disposed = true; };
  }, [selected, loadDetail, onError]);

  const ingest = async (event: FormEvent) => {
    event.preventDefault();
    const lines = parseItems(items);
    if (lines.length === 0) { onError("Add at least one item, one per line."); return; }
    setBusy(true); setNotice(""); setUnknown(null);
    try {
      const created = await api<DatasetDetail>("/api/v1/datasets", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey("ingest") },
        body: JSON.stringify({ name, purpose, source_name: source, items: lines.map((content) => ({ content })) }),
      });
      setNotice(`Ingested ${created.item_count} items. Dataset label: ${created.label ? labelNames[created.label] : "none"}.`);
      await loadList();
      setSelected(created.id);
      await loadDetail(created.id);
    } catch (failure) {
      if (failure instanceof UnknownOutcomeError) { setUnknown(failure.detail); setOpsRefresh((n) => n + 1); }
      else onError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  };

  const dispose = async () => {
    if (!detail) return;
    setBusy(true); setNotice(""); setUnknown(null);
    try {
      const body = asOf ? { as_of: new Date(asOf).toISOString() } : {};
      const result = await api<DisposeOut>(`/api/v1/datasets/${detail.id}/dispose`, {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey("dispose") },
        body: JSON.stringify(body),
      });
      setNotice(`Disposed. Residue is zero in every store (${result.certificate.items_deleted} items removed).`);
      await loadList();
      await loadDetail(detail.id);
    } catch (failure) {
      if (failure instanceof UnknownOutcomeError) { setUnknown(failure.detail); setOpsRefresh((n) => n + 1); }
      else onError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  };

  const verify = (id: string) => api<VerifyOut>(`/api/v1/disposal-certificates/${id}/verify`);

  return <section className="fade-in lifecycle-console">
    <div className="section-heading"><span className="eyebrow">WORKSPACE / LIFECYCLE CONSOLE</span>
      <h1>Lifecycle Console</h1>
      <p>Ingest a dataset, watch it classify, retain and dispose, and read the lineage that connects every copy to its source.</p></div>
    {notice && <div className="notice" role="status">{notice}</div>}
    {unknown && <UnknownOutcomeBanner detail={unknown} api={api} onError={onError}
      onResolved={(operation: OperationOut) => {
        setOpsRefresh((n) => n + 1);
        void loadList().catch((failure: unknown) => onError(messageOf(failure)));
        if (operation.reference && operation.operation === "dataset.ingest") setSelected(operation.reference);
      }} />}

    <div className="console-grid">
      <form className="card ingest-form" onSubmit={(event) => { void ingest(event); }}>
        <h2><Upload size={16} /> Ingest a dataset</h2>
        <label>Dataset name<input value={name} onChange={(event) => setName(event.target.value)} minLength={3} maxLength={120} required /></label>
        <label>Purpose<input value={purpose} onChange={(event) => setPurpose(event.target.value)} minLength={5} maxLength={200} required /></label>
        <label>Source system<input value={source} onChange={(event) => setSource(event.target.value)} pattern="[a-z0-9][a-z0-9-]*" required /></label>
        <label>Items, one per line (up to 50)
          <textarea value={items} onChange={(event) => setItems(event.target.value)} rows={7} aria-describedby="items-hint" />
        </label>
        <small id="items-hint">Text is treated as untrusted data. Identifiers are classified, then redacted in every derived copy.</small>
        <button className="primary" disabled={busy}>{busy ? "Working..." : "Ingest and classify"}</button>
      </form>

      <div className="dataset-list" aria-label="Datasets">
        <h2>Datasets</h2>
        {datasets.length === 0 && <p className="muted">No datasets yet. Ingest one to start the lifecycle.</p>}
        {datasets.map((dataset) => <button key={dataset.id}
          className={`card dataset-row ${selected === dataset.id ? "selected" : ""}`}
          aria-pressed={selected === dataset.id} onClick={() => setSelected(dataset.id)}>
          <strong>{dataset.name}</strong>
          <span className={`stage-pill stage-${dataset.stage}`}>{stageNames[dataset.stage]}</span>
          <small>{dataset.item_count} items · {dataset.label ? labelNames[dataset.label] : "unlabelled"} · {dataset.source_name}</small>
        </button>)}
      </div>
    </div>

    {detail && <section className="card dataset-detail" aria-label={`Dataset ${detail.name}`}>
      <div className="detail-head">
        <div><span className="eyebrow">DATASET / {detail.source_name}</span><h2>{detail.name}</h2><p>{detail.purpose}</p></div>
        <div className="detail-actions">
          <label className="as-of">Evaluate as of (lab clock, optional)
            <input type="date" value={asOf} onChange={(event) => setAsOf(event.target.value)} aria-describedby="asof-hint" />
          </label>
          <small id="asof-hint">A simulated date needs ALLOW_SIMULATED_CLOCK on the server. Blank uses the wall clock.</small>
          <button className="danger" disabled={busy || !governance || !canDispose(detail)} onClick={() => { void dispose(); }}>
            <Trash2 size={15} /> Dispose dataset
          </button>
          {!governance && <small>Disposal needs a governance key.</small>}
        </div>
      </div>

      <LifecycleTrack stage={detail.stage} />

      <dl className="fact-grid">
        <div><dt>Dataset label</dt><dd>{detail.label ? labelNames[detail.label] : "None"}</dd></div>
        <div><dt>Items</dt><dd>{detail.item_count}</dd></div>
        <div><dt>Ingested</dt><dd>{formatDateTime(detail.ingested_at)}</dd></div>
        <div><dt>Retain until</dt><dd>{formatDate(detail.retain_until)}</dd></div>
        <div><dt>Schedule version</dt><dd>{detail.retention_schedule_version ?? "Not set"}</dd></div>
        <div><dt>Legal hold</dt><dd>{detail.hold_active ? "Active" : "None"}</dd></div>
      </dl>

      <h3>Items and labels</h3>
      <div className="table-wrap"><table className="items-table">
        <thead><tr><th>#</th><th>Label</th><th>Rules matched</th><th>Redacted excerpt</th><th>Reason</th></tr></thead>
        <tbody>{detail.items.length === 0 && <tr><td colSpan={5}>Content was removed at disposal.</td></tr>}
          {detail.items.map((item) => <tr key={item.id}>
            <td>{item.position + 1}</td>
            <td><span className={`label-pill label-${item.label}`}>{labelNames[item.label]}</span></td>
            <td>{item.matched_rules.length ? item.matched_rules.map((rule) => ruleNames[rule] ?? rule).join(", ") : "None"}</td>
            <td><code className="excerpt">{item.excerpt}</code></td>
            <td><small>{item.label_reason}</small></td>
          </tr>)}</tbody>
      </table></div>

      {lineage && <LineageGraph lineage={lineage} />}

      <h3>Stage timeline</h3>
      <ol className="timeline">{detail.stages.map((entry) => <li key={`${entry.stage}-${entry.at}`}>
        <span className={`stage-pill stage-${entry.stage}`}>{entry.stage}</span>
        <span>{entry.detail}</span><small>{formatDateTime(entry.at)}</small>
      </li>)}</ol>

      {certificate && <CertificateCard certificate={certificate} verify={verify} />}
    </section>}
    {!detail && <p className="muted"><Layers size={14} /> Select a dataset to see its lifecycle.</p>}
    <OperationsPanel api={api} onError={onError} refreshKey={opsRefresh} />
  </section>;
}
