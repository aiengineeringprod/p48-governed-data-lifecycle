import type { Label, Stage } from "./types";

export const labelNames: Record<Label, string> = {
  public: "Public",
  internal: "Internal",
  confidential: "Confidential",
  restricted: "Restricted",
};

export const stageNames: Record<Stage, string> = {
  ingested: "Ingested",
  classified: "Classified",
  retained: "Retained",
  held: "Held",
  disposed: "Disposed",
};

export const storeNames: Record<string, string> = {
  data_items: "Source items",
  derived_artifacts: "Derived artifacts",
  lineage_edges: "Lineage edges",
};

export const ruleNames: Record<string, string> = {
  "R1-PAYMENT-CARD": "Payment card (Luhn)",
  "R2-NATIONAL-ID": "National ID pattern",
  "R3-EMAIL": "Email address",
  "R4-PHONE": "Phone number",
  "R5-INTERNAL-KEYWORD": "Internal keyword",
};

export function formatDate(value: string | null | undefined): string {
  if (!value) return "Not set";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Invalid date";
  return date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "Not set";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Invalid date";
  return date.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
}

export function shortHash(value: string): string {
  return value.length <= 16 ? value : `${value.slice(0, 10)}...${value.slice(-6)}`;
}

export function residueSummary(residue: Record<string, number>): string {
  const entries = Object.entries(residue);
  if (entries.every(([, count]) => count === 0)) return "Zero rows in every store";
  return entries.filter(([, count]) => count > 0).map(([store, count]) => `${storeNames[store] ?? store}: ${count}`).join(", ");
}

export function reasonText(code: string): string {
  const reasons: Record<string, string> = {
    LEGAL_HOLD_ACTIVE: "Legal hold active",
    RETENTION_NOT_EXPIRED: "Retention not yet ended",
    DATASET_ALREADY_DISPOSED: "Already disposed",
    "Retention ended, no hold": "Retention ended, no hold",
  };
  return reasons[code] ?? code;
}
