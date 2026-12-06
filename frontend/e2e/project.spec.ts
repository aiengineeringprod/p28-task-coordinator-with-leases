import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const apiKey = process.env.P28_OPERATOR_KEY || process.env.P28_E2E_OPERATOR_KEY || "";
const screenshots = process.env.P28_SCREENSHOT_DIR ||
  fileURLToPath(new URL("../../docs/screenshots", import.meta.url));

test.beforeAll(() => {
  if (!apiKey) throw new Error("P28_OPERATOR_KEY is required for end-to-end testing");
});

test("connects, shows the knowledge base, and runs a replayable scenario on the board", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "P28 Task Coordinator" })).toBeVisible();
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();

  const knowledge = page.getByRole("navigation", { name: "Knowledge Base" });
  await expect(knowledge.getByRole("button")).toHaveText(["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"]);
  await expect(page.getByRole("button", { name: "Check My Understanding" })).toBeVisible();

  await page.getByRole("button", { name: "Coordinator Board" }).click();
  await page.getByLabel("Replayable scenario").selectOption("stale-holder-after-pause");
  await page.getByRole("button", { name: "Run scenario" }).click();
  await expect(page.getByRole("table", { name: "Scenario steps" })).toContainText("Stale fencing token", { timeout: 15000 });
  await expect(page.getByTestId("fencing-token").first()).toBeVisible();
  await page.screenshot({ path: join(screenshots, "coordinator-board.png"), fullPage: true });
  await page.getByRole("button", { name: "Task Console", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Task Console" })).toBeVisible();
  await page.screenshot({ path: join(screenshots, "task-console.png"), fullPage: true });
  await page.getByRole("button", { name: "Audit Trail", exact: true }).click();
  await expect(page.getByRole("table", { name: "Audit events" })).toContainText("rejected");
  await page.screenshot({ path: join(screenshots, "audit-trail.png"), fullPage: true });
});

test("quiz page opens from the sidebar", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: "Connect" }).click();
  for (const [label, filename] of [
    ["About this Project", "about-project"], ["Code Explained", "code-explained"],
    ["Tools & Frameworks", "tools-frameworks"], ["Term Glossary", "term-glossary"],
    ["API Explorer", "api-explorer"],
  ]) {
    await page.getByRole("button", { name: label, exact: true }).click();
    if (label === "Code Explained") await expect(page.locator(".source-code")).toContainText("def ");
    if (label === "API Explorer") await expect(page.getByRole("table", { name: "API operations" })).toContainText("/api/v1/");
    await page.screenshot({ path: join(screenshots, `${filename}.png`), fullPage: true });
  }
  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
  await expect(page.locator("article.question")).toHaveCount(7);
  for (let index = 0; index < 7; index += 1) {
    await page.locator("article.question").nth(index).getByRole("button").first().click();
  }
  await page.getByRole("button", { name: "Check all 7 answers" }).click();
  await expect(page.locator(".quiz-score[role='status']")).toContainText("/ 7 correct");
  await page.screenshot({ path: join(screenshots, "understanding.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Coordinator Board", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Coordinator Board" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await page.screenshot({ path: join(screenshots, "mobile.png"), fullPage: true });
});
