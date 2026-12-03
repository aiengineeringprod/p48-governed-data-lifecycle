import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, sourceCaptions, tools } from "./knowledge-data";

export const sourceModules = Object.keys(sourceCaptions);

export function LifecycleFigure() {
  const stages = [
    ["01", "Ingested", "Items arrive with a content hash"],
    ["02", "Classified", "Rules give each item a label"],
    ["03", "Retained", "Shortest period sets the end date"],
    ["04", "Held or disposed", "A hold freezes; the gate disposes"],
  ];
  return <div className="lifecycle-figure" aria-label="Dataset moves from ingested to classified to retained, then held or disposed">
    {stages.map(([number, title, caption], index) => <div className="arch-pair" key={number}>
      <div className={`arch-node node-${index % 4} lifecycle-node`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
      {index < stages.length - 1 && <ArrowRight className="flow-arrow" size={18} />}
    </div>)}
  </div>;
}

export function DisposalOrderFigure() {
  const stores = ["Derived artifacts", "Lineage edges", "Source items"];
  return <figure className="retry-flow card" aria-label="Disposal order: derived artifacts, then lineage edges, then source items">
    <svg viewBox="0 0 760 170" role="img" aria-labelledby="disposal-title">
      <title id="disposal-title">Copies are removed before their source, then residue is counted in every store</title>
      <path className="flow-track" d="M90 85 H670" />
      <path className="flow-pulse" d="M90 85 H670" />
      {stores.map((label, index) => {
        const x = 90 + index * 290;
        return <g key={label}>
          <rect x={x - 80} y={62} width={160} height={46} rx={10} className={index === 2 ? "node-back" : "node-step"} />
          <text x={x} y={90} textAnchor="middle" className="svg-label">{label}</text>
        </g>;
      })}
      <path className="flow-return" d="M670 118 C670 160 90 160 90 118" />
      <text x={380} y={156} textAnchor="middle" className="svg-caption">residue is counted after the last delete; a delete reply alone never proves disposal</text>
    </svg>
    <figcaption>Copies go first so nothing outlives its source. Residue is then counted, and the whole disposal rolls back if any remains.</figcaption>
  </figure>;
}

export function RulesGrid() {
  const rules = [
    ["Classification", "Deterministic labels from pattern rules. A declared label can raise, never lower."],
    ["Retention", "A versioned schedule per label. Datasets keep the version they were retained under."],
    ["Legal hold", "One active hold per dataset. A hold blocks disposal and sweeps, and release deletes nothing."],
    ["Disposal gate", "Disposed, then hold, then retention. One decision point, with a status code for each refusal."],
    ["Lineage", "Source to item to derived artifact. Every node must trace back to the source."],
    ["Audit", "A per-tenant hash chain records every decision, including the refused ones."],
  ];
  return <div className="knowledge-grid">{rules.map(([title, body]) => <article className="card" key={title}>
    <ShieldCheck className="teal" /><h2>{title}</h2><p>{body}</p></article>)}</div>;
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P48</span>
      <h1>{page}</h1><p>Classify what enters, keep it for the right period, freeze it when the law asks, and prove what was removed.</p></div>
    {page === "About this Project" && <>
      <article className="hero knowledge-hero"><div><span className="pill">GOVERNED DATA LIFECYCLE</span>
        <h2>Every dataset has a<br />label, a clock and<br />a certificate.</h2>
        <p>Ingest a dataset, let deterministic rules classify it, set its retention, freeze it with a legal hold when needed, and dispose of it with a receipt that recounts the residue.</p></div>
        <Layers size={100} strokeWidth={1} /></article>
      <LifecycleFigure />
      <DisposalOrderFigure />
      <RulesGrid />
      <div className="knowledge-grid">
        <article className="card"><BookOpen className="teal" /><h2>Copies are personal data</h2>
          <p>A redacted excerpt or a digest is still derived from a person's text. Every copy is tracked by lineage and removed at disposal.</p></article>
        <article className="card"><CheckCircle2 className="teal" /><h2>Refusals are evidence</h2>
          <p>A blocked disposal is written to the audit chain with its code. The record shows the rule worked, not just that data went.</p></article>
      </div></>}
    {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
      <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
        <h2>{term}</h2><p>{definition}</p></article>)}</div>}
    {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
      <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
        <h2>{name}</h2><p>{description}</p></article>)}</div>}
    {page === "Code Explained" && <>
      <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
        <p>These are allowlisted backend modules, read from the API. Configuration, keys and environment files are never exposed.</p></div></div>
      <div className="tabs">{sourceModules.map((name) =>
        <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}</button>)}</div>
      <div className="code-caption">{sourceCaptions[module]}</div>
      <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
    </>}
  </section>;
}
