import { describe, expect, test } from "vitest";
import { formatDate, labelNames, reasonText, residueSummary, shortHash } from "./format";

describe("format", () => {
  test("residue summary says zero only when every store is empty", () => {
    expect(residueSummary({ data_items: 0, derived_artifacts: 0, lineage_edges: 0 })).toBe("Zero rows in every store");
    expect(residueSummary({ data_items: 2, derived_artifacts: 0, lineage_edges: 0 })).toBe("Source items: 2");
  });

  test("hashes are shortened but keep both ends", () => {
    const hash = "a".repeat(10) + "b".repeat(40) + "c".repeat(6);
    expect(shortHash(hash)).toBe(`${"a".repeat(10)}...${"c".repeat(6)}`);
    expect(shortHash("short")).toBe("short");
  });

  test("dates handle missing and invalid values", () => {
    expect(formatDate(null)).toBe("Not set");
    expect(formatDate("not a date")).toBe("Invalid date");
    expect(formatDate("2027-01-01T00:00:00Z")).toContain("2027");
  });

  test("policy codes map to plain reasons and labels are named", () => {
    expect(reasonText("LEGAL_HOLD_ACTIVE")).toBe("Legal hold active");
    expect(reasonText("UNKNOWN_CODE")).toBe("UNKNOWN_CODE");
    expect(labelNames.restricted).toBe("Restricted");
  });
});
