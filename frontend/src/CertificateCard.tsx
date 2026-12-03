import { useState } from "react";
import { BadgeCheck, ShieldX } from "lucide-react";
import { formatDateTime, labelNames, residueSummary, shortHash } from "./format";
import type { Certificate, VerifyOut } from "./types";

/** Disposal certificate: what was removed, what remains, and a check that recomputes both. */
export default function CertificateCard({ certificate, verify }: {
  certificate: Certificate;
  verify: (id: string) => Promise<VerifyOut>;
}) {
  const [result, setResult] = useState<VerifyOut | null>(null);
  const [failure, setFailure] = useState("");
  const check = async () => {
    setFailure("");
    try {
      setResult(await verify(certificate.id));
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "Verification failed");
    }
  };
  const counts = Object.entries(certificate.label_counts)
    .map(([label, count]) => `${labelNames[label as keyof typeof labelNames] ?? label} ${count}`)
    .join(", ");
  return <article className="card certificate-card" aria-label={`Disposal certificate ${shortHash(certificate.id)}`}>
    <div className="certificate-head">
      <div>
        <span className="eyebrow">DISPOSAL CERTIFICATE / {certificate.status.toUpperCase()}</span>
        <h2>Removed on {formatDateTime(certificate.disposed_at)}</h2>
      </div>
      <span className={`status-pill ${result ? (result.valid ? "ok" : "bad") : "neutral"}`}>
        {result ? (result.valid ? <><BadgeCheck size={14} /> Valid now</> : <><ShieldX size={14} /> Not valid</>) : "Not yet checked"}
      </span>
    </div>
    <dl className="certificate-facts">
      <div><dt>Items deleted</dt><dd>{certificate.items_deleted}</dd></div>
      <div><dt>Artifacts deleted</dt><dd>{certificate.artifacts_deleted}</dd></div>
      <div><dt>Lineage edges deleted</dt><dd>{certificate.lineage_edges_deleted}</dd></div>
      <div><dt>Labels at disposal</dt><dd>{counts || "None"}</dd></div>
      <div><dt>Residue after</dt><dd>{residueSummary(certificate.residue_after)}</dd></div>
      <div><dt>Hold check</dt><dd>{certificate.hold_check}</dd></div>
      <div><dt>Evaluated as of</dt><dd>{formatDateTime(certificate.evaluated_as_of)} ({certificate.clock} clock)</dd></div>
      <div><dt>Policy</dt><dd><code>{certificate.policy_version}</code></dd></div>
      <div><dt>Receipt hash</dt><dd><code title={certificate.receipt_hash}>{shortHash(certificate.receipt_hash)}</code></dd></div>
      <div><dt>Dataset reference</dt><dd><code title={certificate.dataset_ref}>{shortHash(certificate.dataset_ref)}</code></dd></div>
    </dl>
    {result && <div className="verify-result" role="status">
      <strong>{result.valid ? "Receipt matches and residue is zero." : "Verification failed."}</strong>
      <span>Hash {result.hash_matches ? "matches" : "does not match"}. Residue now: {residueSummary(result.residue_now)}.</span>
    </div>}
    {failure && <p className="form-error" role="alert">{failure}</p>}
    <button className="secondary" onClick={() => { void check(); }}>Verify certificate</button>
  </article>;
}
