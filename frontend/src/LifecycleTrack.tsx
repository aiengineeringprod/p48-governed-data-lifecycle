import { CheckCircle2, CircleDashed, Lock, Trash2 } from "lucide-react";
import { trackNodes } from "./lifecycle-logic";
import type { Stage } from "./types";

const stateText: Record<string, string> = {
  done: "Complete",
  active: "Current",
  blocked: "Hold active",
  pending: "Pending",
};

/**
 * Animated lifecycle: ingested -> classified -> retained -> held or disposed.
 * The progress bar grows to the current station and a pulse marks it. CSS animations are switched off
 * under prefers-reduced-motion, so the same state is shown without movement.
 */
export default function LifecycleTrack({ stage }: { stage: Stage }) {
  const nodes = trackNodes(stage);
  const activeIndex = Math.max(0, nodes.findIndex((node) => node.state === "active" || node.state === "blocked"));
  const progress = (activeIndex / (nodes.length - 1)) * 100;
  return <div className={`lifecycle-track stage-${stage}`} data-testid="lifecycle-track"
    aria-label={`Lifecycle stage: ${stage}`}>
    <div className="track-rail" aria-hidden="true">
      <div className="track-progress" style={{ width: `${progress}%` }} />
    </div>
    <ol className="track-stations">
      {nodes.map((node, index) => {
        const Icon = node.id === "terminal" ? (stage === "disposed" ? Trash2 : stage === "held" ? Lock : CircleDashed)
          : node.state === "done" ? CheckCircle2 : CircleDashed;
        return <li key={node.id} className={`station ${node.state}`}
          aria-current={node.state === "active" || node.state === "blocked" ? "step" : undefined}
          data-state={node.state}>
          <span className="station-dot"><Icon size={16} /></span>
          <strong>{node.label}</strong>
          <small>{stateText[node.state]}</small>
          {index === activeIndex && <span className="station-pulse" aria-hidden="true" />}
        </li>;
      })}
    </ol>
  </div>;
}
