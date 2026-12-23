// @ts-check
// Dry runs, the "no successful run" limit, and what Settings says about alerts and backups.
const { test, expect } = require("@playwright/test");
const { login, csrfHeaders, createJob } = require("./helpers");

test.describe("Dry runs and alerts", () => {
  let job;

  test.beforeEach(async ({ page }) => {
    await login(page);
    job = await createJob(page, {
      name: `Dry ${Date.now()}`, source: "/etc/hostname", destination: `/tmp/rynctl-dry-${Date.now()}/`, flags: "-t",
    });
  });

  test.afterEach(async ({ page }) => {
    const headers = await csrfHeaders(page);
    await expect.poll(async () => (await page.request.delete(`/api/jobs/${job.id}`, { headers })).status()).not.toBe(409);
  });

  const runs = async (page) => (await page.request.get(`/api/jobs/${job.id}/runs`)).json();

  test("a dry run says what would happen, then the job can be run for real", async ({ page }) => {
    await page.goto("/#jobs");
    await page.getByRole("button", { name: `Dry run ${job.name}` }).click();
    const dialog = page.getByRole("dialog", { name: `Dry run of ${job.name}` });
    await expect(dialog.getByText(/A real run would copy 1 file .* Nothing has been changed/)).toBeVisible();
    await expect(dialog.getByLabel("Log output")).toContainText("hostname");
    await expect(page.getByRole("row", { name: new RegExp(job.name) })).toContainText("never run");

    await dialog.getByRole("button", { name: "Run Job Now" }).click();
    await expect(dialog).toHaveCount(0);
    await expect.poll(async () => (await runs(page)).map((r) => [r.dry_run, r.status])).toEqual([[0, "success"], [1, "success"]]);

    await page.goto("/#runs");
    const rows = page.getByRole("row", { name: new RegExp(job.name) });
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(1)).toContainText("Dry run");
    await expect(rows.nth(0)).not.toContainText("Dry run");
  });

  test("the limit for days without success is saved with the job", async ({ page }) => {
    await page.goto("/#jobs");
    await page.getByRole("button", { name: `Edit ${job.name}` }).click();
    await page.getByLabel("Alert After Days Without Success").fill("3");
    await page.getByRole("button", { name: "Save Changes" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await page.getByRole("button", { name: `Edit ${job.name}` }).click();
    await expect(page.getByLabel("Alert After Days Without Success")).toHaveValue("3");
  });

  test("settings show alert channels and the last automatic backup", async ({ page }) => {
    await page.goto("/#settings");
    await expect(page.getByRole("heading", { name: "Alerts" })).toBeVisible();
    await expect(page.getByText(/No alert channels are set up|Send Test Alert/)).toBeVisible();
    await expect(page.getByText(/Automatic backup: daily, keeping 7 in .*Last one/)).toBeVisible();
  });
});
