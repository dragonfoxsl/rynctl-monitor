// @ts-check
// Automated accessibility scan (axe-core) over the main authenticated pages.
// Runs in the Dockerized Playwright image: make e2e-tests
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;
const { login, csrfHeaders, createJob } = require("./helpers");

const PAGES = [
  ["dashboard", "#dashboard"],
  ["jobs", "#jobs"],
  ["runs", "#runs"],
  ["flags", "#flags"],
  ["create-job", "#create-job"],
  ["crontab", "#crontab"],
  ["settings", "#settings"],
  ["users", "#users"],
];

// Fails on serious or critical violations, with a readable summary.
async function expectAccessible(page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const summary = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => n.target.join(" ")) }));
  expect(summary, JSON.stringify(summary, null, 2)).toEqual([]);
}


test.describe("Accessibility (axe-core)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  for (const colorScheme of /** @type {const} */ (["light", "dark"])) {
    for (const [name, hash] of PAGES) {
      test(`no serious or critical a11y violations on ${name} (${colorScheme})`, async ({ page }) => {
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto(`/${hash}`);
        await page.waitForLoadState("networkidle");
        await expectAccessible(page);
      });
    }
  }

  test("no serious or critical a11y violations in dialogs", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const job = await createJob(page, { name: `Dialogs ${Date.now()}` });
    try {
      for (const action of ["Edit", "Delete"]) {
        await page.goto("/#jobs");
        await page.getByRole("button", { name: `${action} ${job.name}` }).click();
        await expect(page.getByRole("dialog")).toBeVisible();
        await expectAccessible(page);
        await page.keyboard.press("Escape");
      }
      await page.goto("/#users");
      await page.getByRole("button", { name: "Add New User" }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await expectAccessible(page);
    } finally {
      await page.request.delete(`/api/jobs/${job.id}`, { headers: await csrfHeaders(page) });
    }
  });
});
