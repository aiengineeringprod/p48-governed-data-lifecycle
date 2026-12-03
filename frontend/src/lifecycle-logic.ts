import type { DatasetSummary, Label, Stage } from "./types";

export const MAX_ITEMS = 50;
export const LABEL_ORDER: Label[] = ["public", "internal", "confidential", "restricted"];

export type NodeState = "done" | "active" | "pending" | "blocked";

export interface TrackNode {
  id: "ingested" | "classified" | "retained" | "terminal";
  label: string;
  state: NodeState;
}

/**
 * The four stations of the animated track: ingested, classified, retained, then the terminal station.
 * The terminal station is "Held" while a hold is active, "Disposed" once disposed, and "Held or disposed"
 * while the dataset is only retained.
 */
export function trackNodes(stage: Stage): TrackNode[] {
  const reached: Record<Stage, number> = { ingested: 0, classified: 1, retained: 2, held: 3, disposed: 3 };
  const index = reached[stage];
  const terminalLabel = stage === "disposed" ? "Disposed" : stage === "held" ? "Held" : "Held or disposed";
  const stations: TrackNode[] = [
    { id: "ingested", label: "Ingested", state: "pending" },
    { id: "classified", label: "Classified", state: "pending" },
    { id: "retained", label: "Retained", state: "pending" },
    { id: "terminal", label: terminalLabel, state: "pending" },
  ];
  return stations.map((node, position) => {
    if (position < index) return { ...node, state: "done" };
    if (position === index) {
      const terminal = node.id === "terminal";
      return { ...node, state: terminal && stage === "held" ? "blocked" : "active" };
    }
    return node;
  });
}

/** Disposal is offered only for a retained dataset with no active hold. */
export function canDispose(dataset: Pick<DatasetSummary, "stage" | "hold_active" | "status">): boolean {
  return dataset.status === "active" && dataset.stage === "retained" && !dataset.hold_active;
}

/** A hold can be placed on any active dataset that is not already held. */
export function canPlaceHold(dataset: Pick<DatasetSummary, "status" | "hold_active">): boolean {
  return dataset.status === "active" && !dataset.hold_active;
}

export function labelRank(label: Label): number {
  return LABEL_ORDER.indexOf(label);
}

export function highestLabel(labels: Label[]): Label | null {
  if (labels.length === 0) return null;
  return labels.reduce((top, next) => (labelRank(next) > labelRank(top) ? next : top));
}

/** One item per line. Blank lines are dropped and the list is capped at the API limit. */
export function parseItems(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .slice(0, MAX_ITEMS);
}

export const SAMPLE_ITEMS = [
  "Contact Priya at priya.n@example.com about the renewal before 14 Dec.",
  "Q3 roadmap: unreleased pricing tier for SMB accounts, do not share.",
  "Card on file 4111 1111 1111 1111 for the annual plan, billed monthly.",
  "Thanks for the quick reply about the invoice layout.",
].join("\n");
