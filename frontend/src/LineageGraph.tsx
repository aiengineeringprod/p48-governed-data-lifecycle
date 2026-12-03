import { CheckCircle2, TriangleAlert } from "lucide-react";
import type { LineageNode, LineageOut } from "./types";

const ROW = 58;
const TOP = 46;
const COLUMN = { source: 110, item: 380, artifact: 650 };

function rowsFor(count: number): number {
  return Math.max(count, 1);
}

/**
 * Lineage graph: source (left), items (middle), derived artifacts (right). Every edge is drawn
 * from the node it came from, so a missing edge is visible as a gap. Edges animate with a dash
 * flow unless the user asks for reduced motion.
 */
export default function LineageGraph({ lineage }: { lineage: LineageOut }) {
  const sources = lineage.nodes.filter((node) => node.kind === "source");
  const items = lineage.nodes.filter((node) => node.kind === "item");
  const artifacts = lineage.nodes.filter((node) => node.kind === "artifact");
  const height = TOP * 2 + Math.max(rowsFor(items.length), rowsFor(artifacts.length)) * ROW;
  const position = new Map<string, { x: number; y: number }>();
  sources.forEach((node) => position.set(node.id, { x: COLUMN.source, y: height / 2 }));
  items.forEach((node, index) => position.set(node.id, { x: COLUMN.item, y: TOP + index * ROW + ROW / 2 }));
  artifacts.forEach((node, index) => position.set(node.id, { x: COLUMN.artifact, y: TOP + index * ROW + ROW / 2 }));

  const curve = (from: { x: number; y: number }, to: { x: number; y: number }) => {
    const mid = (from.x + to.x) / 2;
    return `M ${from.x + 62} ${from.y} C ${mid} ${from.y}, ${mid} ${to.y}, ${to.x - 62} ${to.y}`;
  };

  const nodeBox = (node: LineageNode) => {
    const point = position.get(node.id);
    if (!point) return null;
    const title = node.kind === "source" ? `Source: ${node.name}` : `${node.name} (${node.label})`;
    return <g key={node.id} className={`lineage-node ${node.kind} label-${node.label}`} transform={`translate(${point.x - 62} ${point.y - 18})`}>
      <title>{title}</title>
      <rect width="124" height="36" rx="9" />
      <text x="62" y="22" textAnchor="middle">{node.name}</text>
    </g>;
  };

  return <figure className="lineage-figure card" aria-label="Lineage graph from source to derived artifacts">
    <div className="lineage-head">
      <h2>Lineage</h2>
      {lineage.completeness.complete
        ? <span className="status-pill ok"><CheckCircle2 size={14} /> Complete from source</span>
        : <span className="status-pill bad"><TriangleAlert size={14} /> {lineage.completeness.missing.length} gaps</span>}
    </div>
    <svg viewBox={`0 0 780 ${height}`} role="img" aria-labelledby="lineage-title" className="lineage-svg">
      <title id="lineage-title">Source to item to derived artifact lineage with {items.length} items and {artifacts.length} artifacts</title>
      {lineage.edges.map((edge) => {
        const from = position.get(edge.from_id);
        const to = position.get(edge.to_id);
        if (!from || !to) return null;
        return <path key={`${edge.from_id}-${edge.to_id}`} className={`lineage-edge ${edge.relation}`} d={curve(from, to)} />;
      })}
      {lineage.nodes.map(nodeBox)}
      <text x={COLUMN.source} y={height - 8} textAnchor="middle" className="lineage-caption">source</text>
      <text x={COLUMN.item} y={height - 8} textAnchor="middle" className="lineage-caption">items</text>
      <text x={COLUMN.artifact} y={height - 8} textAnchor="middle" className="lineage-caption">derived artifacts</text>
    </svg>
    {!lineage.completeness.complete && <ul className="gap-list">{lineage.completeness.missing.map((gap) => <li key={gap}>{gap}</li>)}</ul>}
    <figcaption>Ingested edges leave the source. Derived edges leave each item for every copy computed from it.</figcaption>
  </figure>;
}
