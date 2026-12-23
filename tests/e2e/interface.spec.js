// @ts-check
// Behavior that only shows in a browser: dialogs, unsaved edits, expired
// sessions, read-only access, run failures, and the phone layout.
const { test, expect } = require("@playwright/test");
const { login, csrfHeaders, createJob } = require("./helpers");

let created = [];

async function addJob(page, overrides) {
  const job = await createJob(page, overrides);
  created.push(job.id);
  return job;
}

test.describe("Interface", () => {
  test.beforeEach(async ({ page }) => {
    created = [];
    await login(page);
  });

  test.afterEach(async ({ page }) => {
    await login(page);
    const headers = await csrfHeaders(page);
    for (const id of created) await page.request.delete(`/api/jobs/${id}`, { headers });
  });

  test("cloning a job keeps its flags", async ({ page }) => {
    const name = `Clone ${Date.now()}`;
    await addJob(page, { name, flags: "-avhn --delete" });
    await page.goto("/#jobs");
    await page.getByRole("button", { name: `Clone ${name}` }).click();

    const dialog = page.getByRole("dialog", { name: "Clone Job" });
    await expect(dialog.getByRole("button", { name: "-n Dry Run" })).toHaveAttribute("aria-pressed", "true");
    await dialog.getByRole("button", { name: "Create Job" }).click();
    await expect(dialog).toHaveCount(0);

    const jobs = await (await page.request.get("/api/jobs")).json();
    const copy = jobs.find((j) => j.name === `${name} (copy)`);
    created.push(copy.id);
    expect(copy.flags).toBe("-a -v -h -n --delete");
  });

  test("Escape closes only the top dialog, and unsaved edits are kept", async ({ page }) => {
    const name = `Stack ${Date.now()}`;
    await addJob(page, { name });
    await page.goto("/#jobs");
    const edit = page.getByRole("button", { name: `Edit ${name}` });
    await edit.click();
    const form = page.getByRole("dialog", { name: "Edit Job" });
    await expect(form.locator(":focus")).toHaveCount(1);

    await page.locator("#jf-name").fill("Changed name");
    await page.getByRole("button", { name: "Browse for source path" }).click();
    await expect(page.getByRole("dialog", { name: "Browse Server Files" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(1);

    await page.keyboard.press("Escape");
    const question = page.getByRole("dialog", { name: "Discard unsaved changes?" });
    await question.getByRole("button", { name: "Cancel" }).click();
    await expect(page.locator("#jf-name")).toHaveValue("Changed name");

    await page.keyboard.press("Escape");
    await question.getByRole("button", { name: "Discard Changes" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(edit).toBeFocused();
  });

  test("leaving a half-filled new job asks first", async ({ page }) => {
    await page.goto("/#create-job");
    await page.locator("#jf-name").fill("Half done");
    await page.getByRole("link", { name: /^Jobs$/ }).click();
    const question = page.getByRole("dialog", { name: "Discard unsaved changes?" });
    await question.getByRole("button", { name: "Cancel" }).click();
    await expect(page.locator("#jf-name")).toHaveValue("Half done");

    await page.getByRole("link", { name: /^Jobs$/ }).click();
    await question.getByRole("button", { name: "Discard Changes" }).click();
    await expect(page).toHaveURL(/#jobs$/);
  });

  test("a schedule needs a cron expression", async ({ page }) => {
    await page.goto("/#create-job");
    await page.locator("#jf-name").fill("No cron");
    await page.locator("#jf-source").fill("/tmp/a/");
    await page.locator("#jf-dest").fill("/tmp/b/");
    await page.getByRole("switch", { name: /scheduled runs/i }).click();
    await page.getByRole("button", { name: "Create Job" }).click();
    await expect(page.getByText("Enter a cron expression, or turn the schedule off")).toBeVisible();
    await expect(page.locator("#jf-schedule")).toBeFocused();
  });

  test("an expired session leads to sign-in and back to the same page", async ({ page }) => {
    await page.goto("/#jobs");
    await expect(page.getByRole("heading", { name: "Jobs" })).toBeVisible();
    // A request still loading would notice the missing session before the click
    await page.waitForLoadState("networkidle");
    await page.context().clearCookies();
    await page.getByRole("link", { name: /Run History/ }).click();
    await expect(page.getByText("Your session has expired. Sign in again.")).toBeVisible();

    await page.getByPlaceholder(/user/i).fill("admin");
    await page.getByPlaceholder(/pass/i).fill(process.env.RYNCTL_ADMIN_PASSWORD || "");
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("heading", { name: "Run History" })).toBeVisible();
  });

  test("an expired session does not throw away a half-filled job", async ({ page }) => {
    await page.goto("/#create-job");
    await page.locator("#jf-name").fill("Keep me");
    await page.locator("#jf-source").fill("/tmp/a/");
    await page.locator("#jf-dest").fill("/tmp/b/");
    await page.context().clearCookies();
    await page.getByRole("button", { name: "Create Job" }).click();
    await expect(page.getByText(/Sign in from another tab/)).toBeVisible();
    await expect(page.locator("#jf-name")).toHaveValue("Keep me");
  });

  test("a read-only user can look but not change", async ({ page }) => {
    const name = `Viewed ${Date.now()}`;
    await addJob(page, { name });
    const viewer = { username: `viewer${Date.now()}`, password: "ViewerPass123" };
    const res = await page.request.post("/api/users", {
      data: { ...viewer, role: "readonly" },
      headers: await csrfHeaders(page),
    });
    const { id } = await res.json();
    try {
      await login(page, viewer.username, viewer.password);
      await page.goto("/#create-job");
      await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
      await expect(page.getByRole("link", { name: "Create Job" })).toHaveCount(0);

      await page.goto("/#jobs");
      await page.getByRole("button", { name: `View ${name}` }).click();
      const dialog = page.getByRole("dialog", { name: "View Job" });
      await expect(dialog.locator("#jf-name")).toBeDisabled();
      await expect(dialog.getByRole("button", { name: "Save Changes" })).toHaveCount(0);
    } finally {
      await login(page);
      await page.request.delete(`/api/users/${id}`, { headers: await csrfHeaders(page) });
    }
  });

  test("a failed run shows its reason and its log", async ({ page }) => {
    const name = `Fails ${Date.now()}`;
    await addJob(page, { name, source: "/tmp/rynctl-no-such-folder/", destination: "/tmp/rynctl-form-dst/" });
    await page.goto("/#jobs");
    await page.getByRole("button", { name: `Run ${name}`, exact: true }).click();
    await page.getByRole("button", { name: `History ${name}` }).click();

    const row = page.getByRole("row", { name: new RegExp(name) });
    await expect(row).toContainText("No such file or directory", { timeout: 15000 });
    await expect(page.getByRole("row")).toHaveCount(2); // The header and this job's only run
    await row.getByRole("button", { name: /View log/ }).click();
    await expect(page.getByRole("dialog").getByLabel("Log output")).toContainText("change_dir");
  });

  test("fonts load without breaking the content security policy", async ({ page }) => {
    const blocked = [];
    page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) blocked.push(m.text()); });
    await page.goto("/#dashboard");
    await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
    await expect.poll(() => page.evaluate(() =>
      [...document.fonts].some((f) => f.family.includes("Inter") && f.status === "loaded"))).toBe(true);
    expect(blocked).toEqual([]);
  });
});

test.describe("Phone layout", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("every page fits the screen and the menu works", async ({ page }) => {
    await login(page);
    const job = await createJob(page, {
      name: `Phone ${Date.now()} with a long descriptive name`,
      destination: "/srv/backups/a/long/folder/path/that/has/to/wrap/somewhere/",
    });
    try {
      for (const hash of ["dashboard", "jobs", "create-job", "runs", "flags", "crontab", "settings", "users"]) {
        await page.goto(`/#${hash}`);
        await page.waitForLoadState("networkidle");
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow, hash).toBeLessThanOrEqual(0);
      }
      await page.getByRole("button", { name: "Open menu" }).click();
      await page.getByRole("link", { name: /^Jobs$/ }).click();
      await expect(page.locator("aside")).toBeHidden();
      const box = await page.getByRole("button", { name: `Delete ${job.name}` }).boundingBox();
      expect(box && box.x + box.width).toBeLessThanOrEqual(390);
    } finally {
      await page.request.delete(`/api/jobs/${job.id}`, { headers: await csrfHeaders(page) });
    }
  });
});
