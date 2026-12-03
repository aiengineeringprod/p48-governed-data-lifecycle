import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import CertificateCard from "./CertificateCard";
import { shortHash } from "./format";
import type { AuditEvent, AuditVerify, Certificate, Session, VerifyOut } from "./types";

type Api = <T>(path: string, init?: RequestInit) => Promise<T>;

/** Every disposal certificate in the tenant, plus the audit chain check. */
export default function CertificatesPage({ api, session, onError }: {
  api: Api; session: Session; onError: (message: string) => void;
}) {
  const [certificates, setCertificates] = useState<Certificate[]>([]);
  const [chain, setChain] = useState<AuditVerify | null>(null);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const governance = session.role === "governance";

  useEffect(() => {
    let disposed = false;
    api<Certificate[]>("/api/v1/disposal-certificates")
      .then((list) => { if (!disposed) setCertificates(list); })
      .catch((failure: unknown) => { if (!disposed) onError(failure instanceof Error ? failure.message : "Loading failed"); });
    return () => { disposed = true; };
  }, [api, onError]);

  const verifyChain = async () => {
    try {
      const [result, recent] = await Promise.all([
        api<AuditVerify>("/api/v1/audit/verify"),
        api<AuditEvent[]>("/api/v1/audit/events"),
      ]);
      setChain(result);
      setEvents(recent);
    } catch (failure) {
      onError(failure instanceof Error ? failure.message : "Chain check failed");
    }
  };

  const verify = (id: string) => api<VerifyOut>(`/api/v1/disposal-certificates/${id}/verify`);

  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">WORKSPACE / DISPOSAL CERTIFICATES</span>
      <h1>Disposal Certificates</h1>
      <p>Each certificate lists what was removed and proves it is still gone. The audit chain shows the decisions that led there.</p></div>

    {certificates.length === 0 && <div className="card"><p className="muted"><ShieldCheck size={14} /> No dataset has been disposed of in this tenant yet.</p></div>}
    <div className="certificate-list">
      {certificates.map((certificate) => <CertificateCard key={certificate.id} certificate={certificate} verify={verify} />)}
    </div>

    <section className="card audit-card">
      <h2>Audit chain</h2>
      <p>Every ingest, classification, hold, refusal, sweep and disposal is appended to a per-tenant SHA-256 chain.</p>
      {governance
        ? <button className="secondary" onClick={() => { void verifyChain(); }}>Verify chain</button>
        : <p className="small muted">The audit chain needs a governance key.</p>}
      {chain && <p role="status" className={chain.valid ? "ok-text" : "bad-text"}>
        {chain.valid ? `Chain valid: ${chain.events_checked} events, head ${shortHash(chain.head_hash)}.`
          : `Chain broken at sequence ${chain.first_broken_seq}.`}
      </p>}
      {events.length > 0 && <div className="table-wrap"><table>
        <thead><tr><th>Seq</th><th>Event</th><th>Outcome</th><th>Actor</th><th>Hash</th></tr></thead>
        <tbody>{events.slice(0, 12).map((event) => <tr key={event.tenant_seq}>
          <td>{event.tenant_seq}</td><td><code>{event.event_type}</code></td><td>{event.outcome}</td>
          <td>{event.actor}</td><td><code>{shortHash(event.event_hash)}</code></td>
        </tr>)}</tbody></table></div>}
    </section>
  </section>;
}
