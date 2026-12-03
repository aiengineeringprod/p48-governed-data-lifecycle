import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const screenshots = process.env.P48_SCREENSHOT_DIR || fileURLToPath(new URL("../../docs/screenshots", import.meta.url));

test("ingests, holds, sweeps and disposes a dataset with a certificate, and documents the application", async ({ page }) => {
  const governanceKey = process.env.P48_GOVERNANCE_KEY;
  if (!governanceKey) throw new Error("P48_GOVERNANCE_KEY is required for end-to-end testing");
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  const name = `e2e-${Date.now()}`;

  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(governanceKey);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("Connected as governance")).toBeVisible();

  // Ingest and classify: the track reaches Retained and lineage is complete.
  await page.getByLabel("Dataset name").fill(name);
  const ingested = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/datasets");
  await page.getByRole("button", { name: "Ingest and classify", exact: true }).click();
  expect((await ingested).status()).toBe(201);
  await expect(page.getByRole("status")).toContainText("Ingested");
  await expect(page.getByTestId("lifecycle-track")).toHaveClass(/stage-retained/);
  await expect(page.getByText("Complete from source")).toBeVisible();
  await page.screenshot({ path: join(screenshots, "lifecycle-retained.png"), fullPage: true });

  // Retention has not ended on the wall clock, so the gate refuses disposal and deletes nothing.
  await page.getByRole("button", { name: "Dispose dataset", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("RETENTION_NOT_EXPIRED", { timeout: 15000 });
  await page.getByRole("button", { name: "Dismiss error" }).click();

  // Legal hold from the Retention & Holds page.
  await page.getByRole("button", { name: "Retention & Holds", exact: true }).click();
  await page.getByLabel("Dataset").selectOption({ label: name });
  await page.getByRole("button", { name: "Place hold", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Legal hold placed");
  await expect(page.getByRole("cell", { name: name })).toBeVisible();
  await page.screenshot({ path: join(screenshots, "retention-holds.png"), fullPage: true });

  // Held: the console shows the held station and refuses disposal.
  await page.getByRole("button", { name: "Lifecycle Console", exact: true }).click();
  await page.getByRole("button", { name: new RegExp(name) }).click();
  await expect(page.getByTestId("lifecycle-track")).toHaveClass(/stage-held/);
  await expect(page.getByRole("button", { name: "Dispose dataset", exact: true })).toBeDisabled();
  await page.screenshot({ path: join(screenshots, "lifecycle-held.png"), fullPage: true });

  // Release the hold (nothing is deleted), then sweep as of a later simulated date.
  await page.getByRole("button", { name: "Retention & Holds", exact: true }).click();
  await page.getByRole("button", { name: "Release", exact: true }).first().click();
  await expect(page.getByRole("status")).toContainText("Legal hold released");
  await page.getByLabel("Evaluate as of (lab clock, optional)").fill("2040-01-01");
  const swept = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/retention/sweep");
  await page.getByRole("button", { name: "Run retention sweep", exact: true }).click();
  expect((await swept).status()).toBe(200);
  await expect(page.getByRole("status")).toContainText("disposed");
  await page.screenshot({ path: join(screenshots, "retention-sweep.png"), fullPage: true });

  // Certificate: verify it and check the audit chain.
  await page.getByRole("button", { name: "Disposal Certificates", exact: true }).click();
  await page.getByRole("button", { name: "Verify certificate" }).first().click();
  await expect(page.getByRole("status").first()).toContainText("Receipt matches", { timeout: 15000 });
  await page.getByRole("button", { name: "Verify chain", exact: true }).click();
  await expect(page.getByRole("status").last()).toContainText("Chain valid", { timeout: 15000 });
  await page.screenshot({ path: join(screenshots, "disposal-certificate.png"), fullPage: true });

  await page.getByRole("button", { name: "About this Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Copies are personal data" })).toBeVisible();
  await page.screenshot({ path: join(screenshots, "knowledge-base.png"), fullPage: true });

  await page.getByRole("button", { name: "Check My Understanding", exact: true }).click();
  await page.screenshot({ path: join(screenshots, "understanding.png"), fullPage: true });

  await page.getByRole("button", { name: "API Explorer", exact: true }).click();
  await expect(page.getByText("/api/v1/datasets/{dataset_id}/dispose")).toBeVisible();
  await page.screenshot({ path: join(screenshots, "api-explorer.png"), fullPage: true });

  expect(failures).toEqual([]);
});
