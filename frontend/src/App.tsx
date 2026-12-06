import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  ArrowDown, BookOpen, Braces, CircleHelp, Code2, Database, ExternalLink, Info, Layers, LogOut, Scale, ShieldCheck, X, BadgeCheck,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import CertificatesPage from "./CertificatesPage";
import GovernancePage from "./GovernancePage";
import Knowledge from "./Knowledge";
import LifecyclePage from "./LifecyclePage";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import { toUnknownOutcome, UnknownOutcomeError } from "./operation-logic";
import type { ApiOperation, Session, TaxonomyEntry } from "./types";

const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const workspacePages = ["Lifecycle Console", "Retention & Holds", "Disposal Certificates"];

export default function App() {
  const [page, setPage] = useState("Lifecycle Console");
  const [key, setKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [taxonomy, setTaxonomy] = useState<TaxonomyEntry[]>([]);
  const [module, setModule] = useState("lifecycle_disposed");
  const [source, setSource] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);

  const api = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", "X-API-Key": key, ...init?.headers },
    });
    const data = await response.json();
    const unknown = toUnknownOutcome(response.status, data);
    if (unknown) throw new UnknownOutcomeError(unknown);
    if (!response.ok) throw new Error(`${data.error?.code || response.status}: ${data.error?.message || "Request failed"}`);
    return data as T;
  }, [key]);

  useEffect(() => {
    if (!session) return;
    let disposed = false;
    api<TaxonomyEntry[]>("/api/v1/taxonomy").then((list) => { if (!disposed) setTaxonomy(list); })
      .catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "Loading failed"); });
    return () => { disposed = true; };
  }, [api, session]);

  useEffect(() => {
    if (page !== "Code Explained" || !session) return;
    let disposed = false;
    setSource("");
    api<{ source: string }>(`/api/v1/code/${module}`).then((result) => { if (!disposed) setSource(result.source); })
      .catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "Source loading failed"); });
    return () => { disposed = true; };
  }, [api, module, page, session]);

  useEffect(() => {
    if (page !== "API Explorer") return;
    let disposed = false;
    api<{ paths: Record<string, Record<string, { summary?: string }>> }>("/openapi.json").then((schema) => {
      if (!disposed) setOperations(Object.entries(schema.paths).flatMap(([path, methods]) =>
        Object.entries(methods).filter(([method]) => ["get", "post"].includes(method))
          .map(([method, operation]) => ({ path, method, summary: operation.summary || path }))));
    }).catch((failure: unknown) => { if (!disposed) setError(failure instanceof Error ? failure.message : "OpenAPI loading failed"); });
    return () => { disposed = true; };
  }, [api, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/session", { headers: { "X-API-Key": keyDraft } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || "Connection failed");
      setKey(keyDraft); setKeyDraft(""); setSession(result as Session);
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Connection failed"); }
    finally { setBusy(false); }
  };

  const onError = useCallback((message: string) => setError(message), []);

  const nav = (label: string, Icon: LucideIcon, sub = false) => <button key={label}
    className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
    aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
    <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}</button>;

  const workspaceIcons: LucideIcon[] = [Database, Scale, BadgeCheck];
  const knowledgeIcons: Record<string, LucideIcon> = {
    "About this Project": Info,
    "From the Book": BookOpen,
    "Code Explained": Code2,
    "Tools & Frameworks": Layers,
    "Term Glossary": BookOpen,
    "API Explorer": Braces,
  };

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Layers size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
      <div className="project-switch"><span className="project-icon">48</span><div>Governed Data Lifecycle<small>Volume 05 / Project 48</small></div></div>
      <nav aria-label="Main navigation">
        <span className="nav-label">WORKSPACE</span>
        {workspacePages.map((label, index) => nav(label, workspaceIcons[index]))}
        <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
        {knowledgePages.map((label) => nav(label, knowledgeIcons[label] ?? BookOpen, true))}
      </nav>
      <div className="sidebar-bottom">
        {nav("Check My Understanding", CircleHelp)}
        <div className="environment"><span className={`connection-dot ${session ? "online" : ""}`} />
          <div>{session ? `Connected as ${session.role}` : "Workspace disconnected"}<small>{session ? session.tenant_id : "Connect with your API key"}</small></div>
          {session && <button className="icon-button" aria-label="Disconnect" onClick={() => {
            setKey(""); setSession(null); setTaxonomy([]); setSource("");
          }}><LogOut size={15} /></button>}</div>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div>Projects <span>P48</span> / <strong>{page}</strong></div>
        <span className="top-label"><ShieldCheck size={14} /> Tenant-bound</span></header>
      <main>
        {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
        {!session && <form className="connection-card card" onSubmit={(event) => { void connect(event); }}>
          <div><strong>Connect to your lifecycle workspace</strong><p>Use P48_API_KEY to ingest and read, or P48_GOVERNANCE_KEY for holds, schedules, sweeps and disposal, from your local .env. The key stays in memory and is cleared on refresh.</p></div>
          <label className="sr-only" htmlFor="api-key">API key</label>
          <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
          <button className="primary" disabled={busy}>{busy ? "Connecting..." : "Connect"}</button>
        </form>}

        {session && page === "Lifecycle Console" && <LifecyclePage api={api} session={session} onError={onError} />}
        {session && page === "Retention & Holds" && <GovernancePage api={api} session={session} onError={onError} />}
        {session && page === "Disposal Certificates" && <CertificatesPage api={api} session={session} onError={onError} />}

        {page === "API Explorer" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1><p>Every endpoint below is loaded from the running backend's OpenAPI schema.</p></div>
            <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
          <div className="notice">Send X-API-Key on every route. Holds, schedules, sweeps, disposal and audit need a governance credential. Tenant is taken from the credential, never from the body.</div>
          <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
            <span className={`http-method ${operation.method}`}>{operation.method.toUpperCase()}</span><div><code>{operation.path}</code><p>{operation.summary}</p></div><Braces size={18} className="muted" />
          </article>)}</div>
          <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger <ArrowDown size={15} /></button>
          {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
          <div className="knowledge-grid api-examples">
            <article className="card"><h2>Error taxonomy</h2>
              <table className="taxonomy"><thead><tr><th>Category</th><th>Retry</th><th>Meaning</th></tr></thead><tbody>{taxonomy.map((entry) =>
                <tr key={entry.category}><td><code>{entry.category}</code></td><td>{entry.retryable ? "yes" : "no"}</td><td>{entry.meaning}</td></tr>)}</tbody></table></article>
            <article className="card"><h2>Dispose a dataset</h2><pre>{JSON.stringify({ as_of: "2040-01-01T00:00:00Z" }, null, 2)}</pre>
              <p className="muted small">POST /api/v1/datasets/&#123;id&#125;/dispose with Idempotency-Key. A hold returns 423 LEGAL_HOLD_ACTIVE and deletes nothing.</p></article>
          </div>
        </section>}

        {knowledgePages.filter((label) => label !== "API Explorer" && label !== "From the Book").includes(page) &&
          <Knowledge page={page} module={module} setModule={setModule} source={source} />}
        {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
        <footer><span>P48 / Governed Data Lifecycle</span><span>Learning project. Deterministic classification. No production certification.</span></footer>
      </main>
    </div>
  </div>;
}
