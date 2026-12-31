// @ts-check
// Creates and runs jobs only through the web form, the way a person would.
// The fixture source directory is prepared by `make e2e-tests` and CI.
const { test, expect } = require("@playwright/test");
const { login, csrfHeaders } = require("./helpers");

async function findJob(page, name) {
  const jobs = await (await page.request.get("/api/jobs")).json();
  return jobs.find((j) => j.name === name);
}

async function fillForm(page, name, destination) {
  await page.goto("/#create-job");
  await page.locator("#jf-name").pressSequentially(name);
  await page.locator("#jf-source").pressSequentially("/tmp/rynctl-scheduler-src/");
  await page.locator("#jf-dest").pressSequentially(destination);
}

async function cleanUp(page, id) {
  await page.request.delete(`/api/jobs/${id}`, { headers: await csrfHeaders(page) });
}

test.describe("Job form", () => {
  // Away from UTC, so times read in the wrong zone show up as hours old.
  test.use({ timezoneId: "Asia/Colombo" });

  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("a job filled in from top to bottom with default flags runs successfully", async ({ page }) => {
    const name = `Form job ${Date.now()}`;
    await fillForm(page, name, "/tmp/rynctl-form-dst/");
    await expect(page.locator("#jf-name")).toHaveValue(name);
    await page.getByRole("button", { name: "Create Job" }).click();

    await page.getByRole("button", { name: `Run ${name}`, exact: true }).click();
    const { id } = await findJob(page, name);
    await expect
      .poll(async () => (await (await page.request.get(`/api/jobs/${id}/runs`)).json())[0]?.status)
      .toBe("success");
    await page.goto("/#runs");
    await expect(page.getByRole("row", { name: new RegExp(name) })).toContainText("just now");
    await cleanUp(page, id);
  });

  test("settings survive closing their section, and a running job can be stopped", async ({ page }) => {
    const name = `Slow job ${Date.now()}`;
    await fillForm(page, name, "/tmp/rynctl-form-slow/");
    const advanced = page.getByRole("button", { name: /Advanced Options/ });
    await advanced.click();
    // 1 KB/s keeps the run going until it is stopped.
    await page.locator("#jf-bwlimit").fill("1");
    await advanced.click();
    await page.locator("#jf-source").fill("/usr/bin/");
    await page.getByRole("button", { name: "Create Job" }).click();

    await page.getByRole("button", { name: `Run ${name}`, exact: true }).click();
    const job = await findJob(page, name);
    expect(job.bandwidth_limit).toBe("1");
    await page.getByRole("button", { name: `Stop ${name}` }).click();
    await expect
      .poll(async () => (await (await page.request.get(`/api/jobs/${job.id}/runs`)).json())[0]?.error_message)
      .toBe("Stopped by user");
    await cleanUp(page, job.id);
  });

  test("a schedule with a day of month and a weekday is described as either one", async ({ page }) => {
    await page.goto("/#create-job");
    await page.getByRole("switch", { name: /schedule/i }).click();
    await page.locator("#jf-schedule").fill("0 0 1 6 1");
    await expect(page.getByText("At 00:00, on day 1 of the month, or on Monday, in June").first()).toBeVisible();
  });

  test("form cards keep their padding", async ({ page }) => {
    await page.goto("/#create-job");
    const input = page.locator("#jf-name");
    await expect(input).toBeVisible();
    const padding = await input.evaluate((el) => getComputedStyle(el.parentElement.parentElement).padding);
    expect(padding).toBe("20px");
  });
});
