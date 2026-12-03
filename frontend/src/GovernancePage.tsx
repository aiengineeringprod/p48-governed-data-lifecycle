import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { CalendarClock, Lock, Unlock } from "lucide-react";
import { formatDate, formatDateTime, labelNames, reasonText } from "./format";
import { canPlaceHold, LABEL_ORDER } from "./lifecycle-logic";
import { idempotencyKey } from "./LifecyclePage";
import type { DatasetSummary, HoldOut, ScheduleOut, Session, SweepOut } from "./types";

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

const defaultRules = { public: 1825, internal: 1095, confidential: 730, restricted: 365 };

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Request failed";
}

/** Legal holds, retention schedule versions and the retention sweep. Governance actions need a governance key. */
export default function GovernancePage({ api, session, onError }: {
  api: Api; session: Session; onError: (message: string) => void;
}) {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [holds, setHolds] = useState<HoldOut[]>([]);
  const [schedules, setSchedules] = useState<ScheduleOut[]>([]);
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("Regulator request REQ-2026-17");
  const [rules, setRules] = useState<Record<string, number>>(defaultRules);
  const [asOf, setAsOf] = useState("");
  const [sweep, setSweep] = useState<SweepOut | null>(null);
  const [notice, setNotice] = useState("");
  const governance = session.role === "governance";

  const load = useCallback(async () => {
    const [list, heldList, schedule] = await Promise.all([
      api<DatasetSummary[]>("/api/v1/datasets"),
      api<HoldOut[]>("/api/v1/legal-holds"),
      api<ScheduleOut[]>("/api/v1/retention-schedules"),
    ]);
    setDatasets(list);
    setHolds(heldList);
    setSchedules(schedule);
    if (schedule[0]) setRules(schedule[0].rules);
    setTarget((current) => current || (list.find((item) => canPlaceHold(item))?.id ?? ""));
  }, [api]);

  useEffect(() => {
    load().catch((failure: unknown) => onError(messageOf(failure)));
  }, [load, onError]);

  const placeHold = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await api<HoldOut>("/api/v1/legal-holds", { method: "POST", body: JSON.stringify({ dataset_id: target, reason }) });
      setNotice("Legal hold placed. Disposal and sweeps will skip this dataset.");
      await load();
    } catch (failure) {
      onError(messageOf(failure));
    }
  };

  const release = async (id: string) => {
    try {
      await api<HoldOut>(`/api/v1/legal-holds/${id}/release`, { method: "POST" });
      setNotice("Legal hold released. No data was deleted.");
      await load();
    } catch (failure) {
      onError(messageOf(failure));
    }
  };

  const publish = async (event: FormEvent) => {
    event.preventDefault();
    try {
      const created = await api<ScheduleOut>("/api/v1/retention-schedules", { method: "POST", body: JSON.stringify({ rules }) });
      setNotice(`Retention schedule v${created.version} published. New datasets use it.`);
      await load();
    } catch (failure) {
      onError(messageOf(failure));
    }
  };

  const runSweep = async () => {
    try {
      const body = asOf ? { as_of: new Date(asOf).toISOString() } : {};
      const result = await api<SweepOut>("/api/v1/retention/sweep", {
        method: "POST", headers: { "Idempotency-Key": idempotencyKey("sweep") }, body: JSON.stringify(body),
      });
      setSweep(result);
      setNotice(`Sweep finished: ${result.disposed} disposed, ${result.skipped} skipped.`);
      await load();
    } catch (failure) {
      onError(messageOf(failure));
    }
  };

  const nameOf = (id: string) => datasets.find((item) => item.id === id)?.name ?? "Disposed or unknown dataset";

  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">WORKSPACE / RETENTION AND HOLDS</span>
      <h1>Retention &amp; Holds</h1>
      <p>Set how long each label may be kept, freeze datasets under legal hold, and run the sweep that disposes of what has expired.</p></div>
    {!governance && <div className="notice">Holds, schedules and sweeps need a governance key. You can read everything here with an engineer key.</div>}
    {notice && <div className="notice" role="status">{notice}</div>}

    <div className="console-grid">
      <form className="card" onSubmit={(event) => { void placeHold(event); }}>
        <h2><Lock size={16} /> Place a legal hold</h2>
        <label>Dataset
          <select value={target} onChange={(event) => setTarget(event.target.value)} required>
            <option value="" disabled>Choose an active dataset</option>
            {datasets.filter((item) => canPlaceHold(item)).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <label>Reason<input value={reason} onChange={(event) => setReason(event.target.value)} minLength={5} maxLength={200} required /></label>
        <button className="primary" disabled={!governance || !target}>Place hold</button>
      </form>

      <form className="card" onSubmit={(event) => { void publish(event); }}>
        <h2><CalendarClock size={16} /> Retention schedule (days)</h2>
        <div className="rule-inputs">{LABEL_ORDER.map((label) => <label key={label}>{labelNames[label]}
          <input type="number" min={1} max={3650} value={rules[label] ?? ""}
            onChange={(event) => setRules({ ...rules, [label]: Number(event.target.value) })} />
        </label>)}</div>
        <p className="muted small">Restricted data is kept for the shortest period. A new version applies to datasets ingested afterwards.</p>
        <button className="secondary" disabled={!governance}>Publish schedule version</button>
      </form>
    </div>

    <section className="card">
      <h2>Legal holds</h2>
      <div className="table-wrap"><table>
        <thead><tr><th>Dataset</th><th>Reason</th><th>Placed by</th><th>Status</th><th /></tr></thead>
        <tbody>{holds.length === 0 && <tr><td colSpan={5}>No holds in this tenant.</td></tr>}
          {holds.map((hold) => <tr key={hold.id}>
            <td>{nameOf(hold.dataset_id)}</td>
            <td>{hold.reason}<small>{formatDateTime(hold.placed_at)}</small></td>
            <td>{hold.placed_by}</td>
            <td>{hold.active ? <span className="status-pill bad"><Lock size={13} /> Active</span> : <span className="status-pill ok"><Unlock size={13} /> Released {formatDate(hold.released_at)}</span>}</td>
            <td>{hold.active && <button className="secondary" disabled={!governance} onClick={() => { void release(hold.id); }}>Release</button>}</td>
          </tr>)}</tbody>
      </table></div>
    </section>

    <section className="card">
      <h2>Schedule versions</h2>
      <div className="table-wrap"><table>
        <thead><tr>{LABEL_ORDER.map((label) => <th key={label}>{labelNames[label]}</th>)}<th>Version</th><th>Published</th></tr></thead>
        <tbody>{schedules.map((schedule) => <tr key={schedule.version}>
          {LABEL_ORDER.map((label) => <td key={label}>{schedule.rules[label]} d</td>)}
          <td>{schedule.builtin ? "Built-in (0)" : `v${schedule.version}`}</td>
          <td>{schedule.created_at ? formatDateTime(schedule.created_at) : "Default"}</td>
        </tr>)}</tbody>
      </table></div>
    </section>

    <section className="card sweep-card">
      <h2>Retention sweep</h2>
      <p>Disposes every active dataset whose retention has ended and that has no active hold. Held datasets are skipped with their reason.</p>
      <label className="as-of">Evaluate as of (lab clock, optional)
        <input type="date" value={asOf} onChange={(event) => setAsOf(event.target.value)} />
      </label>
      <button className="primary" disabled={!governance} onClick={() => { void runSweep(); }}>Run retention sweep</button>
      {sweep && <div className="table-wrap sweep-results">
        <p className="small">Evaluated as of {formatDateTime(sweep.evaluated_as_of)} on the {sweep.clock} clock.</p>
        <table><thead><tr><th>Dataset</th><th>Outcome</th><th>Reason</th></tr></thead>
          <tbody>{sweep.results.length === 0 && <tr><td colSpan={3}>No dataset had reached its retention end.</td></tr>}
            {sweep.results.map((item) => <tr key={item.dataset_id}>
              <td>{nameOf(item.dataset_id)}</td>
              <td><span className={`status-pill ${item.outcome === "disposed" ? "ok" : "neutral"}`}>{item.outcome}</span></td>
              <td>{reasonText(item.reason)}</td>
            </tr>)}</tbody></table>
      </div>}
    </section>
  </section>;
}
