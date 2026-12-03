import { CircleHelp, BadgeCheck, Info, ShieldCheck } from "lucide-react";
import { operationStateNames } from "./operation-logic";
import type { OperationState } from "./types";

const icons: Record<OperationState, typeof CircleHelp> = {
  unknown_outcome: CircleHelp,
  completed: BadgeCheck,
  applied: BadgeCheck,
  not_applied: Info,
  needs_manual_review: ShieldCheck,
};

/** A state chip. Unknown outcome is amber with a stripe and a pulse; the pulse stops under reduced motion. */
export default function OperationStateChip({ state }: { state: OperationState }) {
  const Icon = icons[state];
  return <span className={`op-state op-state-${state}`} data-state={state}>
    <Icon size={13} aria-hidden="true" />{operationStateNames[state]}
  </span>;
}
