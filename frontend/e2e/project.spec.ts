import { expect, test } from "@playwright/test";

const apiKey = process.env.P28_E2E_OPERATOR_KEY ?? "";

test.skip(!apiKey, "P28_E2E_OPERATOR_KEY is not set; the smoke test needs a live operator key");

test("connects, shows the knowledge base, and runs a replayable scenario on the board", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "P28 Task Coordinator" })).toBeVisible();
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();

  const knowledge = page.getByRole("navigation", { name: "Knowledge Base" });
  await expect(knowledge.getByRole("button")).toHaveText(["About this Project", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"]);
  await expect(page.getByRole("button", { name: "Check My Understanding" })).toBeVisible();

  await page.getByRole("button", { name: "Coordinator Board" }).click();
  await page.getByLabel("Replayable scenario").selectOption("stale-holder-after-pause");
  await page.getByRole("button", { name: "Run scenario" }).click();
  await expect(page.getByRole("table", { name: "Scenario steps" })).toContainText("Stale fencing token", { timeout: 15000 });
  await expect(page.getByTestId("fencing-token").first()).toBeVisible();
});

test("quiz page opens from the sidebar", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();
  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
});
