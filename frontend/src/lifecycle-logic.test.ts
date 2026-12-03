import { describe, expect, test } from "vitest";
import {
  canDispose, canPlaceHold, highestLabel, LABEL_ORDER, labelRank, MAX_ITEMS, parseItems, trackNodes,
} from "./lifecycle-logic";
import type { DatasetSummary, Stage } from "./types";

const base: DatasetSummary = {
  id: "d1", name: "renewal", purpose: "Renewal follow-up", source_name: "crm-export", status: "active",
  label: "restricted", item_count: 3, ingested_at: "2026-01-01T00:00:00Z", retain_until: "2027-01-01T00:00:00Z",
  retention_schedule_version: 0, stage: "retained", hold_active: false,
};

describe("trackNodes", () => {
  test("a retained dataset has three complete stations and a pending terminal station", () => {
    const nodes = trackNodes("retained");
    expect(nodes.map((node) => node.state)).toEqual(["done", "done", "active", "pending"]);
    expect(nodes[3].label).toBe("Held or disposed");
  });

  test("a held dataset blocks at the terminal station", () => {
    const nodes = trackNodes("held");
    expect(nodes[3]).toMatchObject({ label: "Held", state: "blocked" });
    expect(nodes.slice(0, 3).every((node) => node.state === "done")).toBe(true);
  });

  test("a disposed dataset completes every station it passed and ends on Disposed", () => {
    const nodes = trackNodes("disposed");
    expect(nodes[3]).toMatchObject({ label: "Disposed", state: "active" });
  });

  test("an ingested dataset is only at the first station", () => {
    const stages: Stage[] = ["ingested"];
    expect(trackNodes(stages[0]).map((node) => node.state)).toEqual(["active", "pending", "pending", "pending"]);
  });
});

describe("disposal and hold affordances", () => {
  test("disposal is offered only for a retained dataset with no hold", () => {
    expect(canDispose(base)).toBe(true);
    expect(canDispose({ ...base, hold_active: true, stage: "held" })).toBe(false);
    expect(canDispose({ ...base, status: "disposed", stage: "disposed" })).toBe(false);
    expect(canDispose({ ...base, stage: "classified" })).toBe(false);
  });

  test("a hold can be placed only on an active dataset that is not already held", () => {
    expect(canPlaceHold(base)).toBe(true);
    expect(canPlaceHold({ ...base, hold_active: true })).toBe(false);
    expect(canPlaceHold({ ...base, status: "disposed" })).toBe(false);
  });
});

describe("labels", () => {
  test("the label order runs from public to restricted and the highest label wins", () => {
    expect(LABEL_ORDER).toEqual(["public", "internal", "confidential", "restricted"]);
    expect(labelRank("restricted")).toBeGreaterThan(labelRank("public"));
    expect(highestLabel(["public", "confidential", "internal"])).toBe("confidential");
    expect(highestLabel([])).toBeNull();
  });
});

describe("parseItems", () => {
  test("drops blank lines, trims each line and caps the list at the API limit", () => {
    expect(parseItems("  one  \n\n two\n   \nthree")).toEqual(["one", "two", "three"]);
    const many = Array.from({ length: MAX_ITEMS + 5 }, (_, index) => `item ${index}`).join("\n");
    expect(parseItems(many)).toHaveLength(MAX_ITEMS);
  });
});
