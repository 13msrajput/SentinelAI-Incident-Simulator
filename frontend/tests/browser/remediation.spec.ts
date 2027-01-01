import { expect, test } from "@playwright/test";

test.use({ trace: "off" });
test("review, reject and restore a demo fault with fresh observations", async ({
  page,
}, info) => {
  test.setTimeout(115000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/auth/login");
  await button("Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Start traffic").click();
  await button("database healthy").waitFor();
  await button("Activate fault").click();
  await button("database degraded").waitFor();
  await button("Incidents").click();
  await button("database degradation").click();
  await page.getByText("AI investigator", { exact: true }).click();
  await button("Start investigation").click();
  await button("Generate report").click();
  await expect(
    page.getByRole("heading", { name: "Incident briefing" }),
  ).toBeVisible();
  await button("Review simulator remediation").focus();
  await page.keyboard.press("Enter");
  const panel = page.getByRole("region", { name: "Remediation review" });
  await expect(panel.getByText("Recommended", { exact: true })).toBeVisible();
  await expect(panel.getByText(/Restore simulated traffic/)).toBeVisible();
  await expect(panel.getByText(/Related AI investigation/)).toBeVisible();
  // Returning from another tab must refresh all three reads without a 429.
  const incident = new URL(page.url()).searchParams.get("incident");
  expect(incident).toBeTruthy();
  const refreshed = Promise.all(
    ["", "/timeline", "/remediations"].map((suffix) =>
      page.waitForResponse(
        (response) =>
          response.request().method() === "GET" &&
          new URL(response.url()).pathname.endsWith(
            `/incidents/${incident}${suffix}`,
          ) &&
          response.request().resourceType() === "fetch",
      ),
    ),
  );
  await page.evaluate(() =>
    window.dispatchEvent(new Event("visibilitychange")),
  );
  expect((await refreshed).map((response) => response.status())).toEqual([
    200, 200, 200,
  ]);
  const screenshot = async (name: string) => {
    await panel.evaluate((el) => el.scrollIntoView({ block: "start" }));
    await expect
      .poll(() =>
        page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth,
        ),
      )
      .toBeLessThanOrEqual(1);
    await panel.screenshot({ path: info.outputPath(name + ".png") });
  };
  await button("Dry run").click();
  await expect(panel.getByText(/Dry run complete/)).toBeVisible();
  await panel.getByText("Inspect sources and runbook", { exact: true }).click();
  await expect(panel.getByText(/Simulator guide/)).toBeVisible();
  await screenshot("m9-preview");
  await panel.getByText("Inspect sources and runbook", { exact: true }).click();
  await page.route(
    "**/remediations",
    (route) => route.fulfill({ status: 503, json: {} }),
    { times: 1 },
  );
  await button("Request approval").click();
  await expect(panel.getByRole("alert")).toContainText("HTTP 503");
  await button("Refresh review").click();
  await expect(panel.getByText(/No proposals recorded/)).toBeVisible();
  await expect(panel.getByText(/Review refreshed/)).toBeVisible();
  let busyReads = 0;
  await page.route(
    "**/remediations",
    async (route) => {
      busyReads++;
      await route.fulfill({
        status: 429,
        headers: { "X-Incident-Reason": "query_capacity", "Retry-After": "1" },
        body: "",
      });
    },
    { times: 1 },
  );
  await button("Dry run").click();
  await expect(page.getByRole("alert")).toContainText("HTTP 429");
  await button("Retry review").click();
  await expect(panel.getByText(/Review refreshed/)).toBeVisible();
  expect(busyReads).toBe(1);
  await button("Request approval").click();
  await button("Approve").click();
  const approval = page.getByRole("dialog");
  await expect(approval).toHaveAccessibleName(/Approve/i);
  const reason = approval.getByLabel("Decision reason");
  await expect(reason).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(button("Confirm approval")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(reason).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(button("Approve")).toBeFocused();
  const decide = async (name: string) => {
    await button(name).focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    const clock = dialog.getByRole("timer");
    await expect(clock).toContainText(/closes in \d+ s/);
    if (name === "Release to executor") {
      await expect(dialog.getByText(/Approval valid until/)).toBeVisible();
      const remaining = async () =>
        Number((await clock.innerText()).match(/\d+/)?.[0]);
      const first = await remaining();
      expect(first).toBeLessThanOrEqual(45);
      await expect.poll(remaining).toBeLessThan(first);
    }
    await dialog
      .getByLabel("Decision reason")
      .fill("Checked pool observations and caller impact");
    if (name === "Approve")
      await page.screenshot({ path: info.outputPath("m9-approval.png") });
    await button(
      name === "Approve"
        ? "Confirm approval"
        : name === "Reject"
          ? "Confirm rejection"
          : "Confirm release",
    ).click();
    await expect(dialog).toHaveCount(0);
  };
  await decide("Reject");
  await expect(panel.getByText("Rejected", { exact: true })).toBeVisible();
  if (await button("Use dark theme").count())
    await button("Use dark theme").click();
  await page.setViewportSize({ width: 768, height: 1024 });
  await screenshot("m9-rejected-tablet");
  await button("Request approval").click();
  await page.setViewportSize({ width: 1366, height: 768 });
  await decide("Approve");
  await expect(button("Release to executor")).toBeEnabled();
  const start = Date.now();
  await decide("Release to executor");
  await expect(panel.getByText("Verifying", { exact: true })).toBeVisible();
  await screenshot("m9-verifying");
  await expect(panel.getByText("Succeeded", { exact: true })).toBeVisible({
    timeout: 30000,
  });
  await expect(
    panel.getByText("Recovery · Verified", { exact: true }),
  ).toBeVisible();
  console.log(
    "Release dialog to recorded verification (ms)",
    Date.now() - start,
  );
  await screenshot("m9-verified");
  await panel
    .locator("summary")
    .filter({ hasText: /Succeeded · database/ })
    .click();
  await expect(panel.getByText(/Restore committed/).first()).toBeVisible();
  await expect(
    page.getByText("Detected", { exact: false }).first(),
  ).toBeVisible();
  await page.setViewportSize({ width: 360, height: 800 });
  const measurements = panel
    .getByRole("region", { name: "Service measurements" })
    .first();
  await measurements.focus();
  await expect(measurements).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect
    .poll(() => measurements.evaluate((el) => el.scrollLeft))
    .toBeGreaterThan(0);
  const label = measurements.getByRole("rowheader", { name: "Health" });
  const offset = await label.evaluate(
    (el) =>
      el.getBoundingClientRect().left -
      (el.closest(".rm-table")?.getBoundingClientRect().left ?? 0),
  );
  expect(Math.abs(offset)).toBeLessThanOrEqual(1);
  await page.keyboard.press("ArrowLeft");
  await expect.poll(() => measurements.evaluate((el) => el.scrollLeft)).toBe(0);
  await screenshot("m9-history-mobile");
  await page.setViewportSize({ width: 320, height: 675 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      ),
    )
    .toBeLessThanOrEqual(1);
  expect(errors).toEqual([]);
});
