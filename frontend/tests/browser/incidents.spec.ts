import { expect, test } from "@playwright/test";

test.use({ trace: "off" });
test("respond to a correlated database incident and preserve its review", async ({
  page,
}, info) => {
  test.setTimeout(120000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/auth/login");
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await page.getByRole("button", { name: "Start traffic" }).click();
  await page.getByRole("button", { name: "database healthy" }).waitFor();
  await page.getByRole("button", { name: "Activate fault" }).click();
  await page.getByRole("button", { name: "database degraded" }).waitFor();
  const nav = page.getByRole("navigation", { name: "Operational views" });
  await nav.getByRole("button", { name: "Incidents", exact: true }).focus();
  await page.keyboard.press("Enter");
  const incident = page.getByRole("button", {
    name: "database degradation",
    exact: true,
  });
  await expect(incident).toBeVisible();
  const dark = page.getByRole("button", { name: "Use dark theme" });
  if (await dark.count()) await dark.click();
  await page.screenshot({ path: info.outputPath("m6-queue.png") });
  const started = Date.now();
  await incident.click();
  await expect(
    page.getByText("Candidate origins", { exact: true }).first(),
  ).toBeVisible();
  console.log("Queue selection to rendered incident ms", Date.now() - started);
  await page.screenshot({ path: info.outputPath("m6-detail.png") });
  const operation = page.getByRole("combobox", {
    name: "Operation",
    exact: true,
  });
  async function save(action: string) {
    const done = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().endsWith("/commands"),
    );
    await page.getByRole("button", { name: action, exact: true }).click();
    expect((await done).status()).toBe(200);
    await expect(operation).toHaveValue("");
    await expect(operation).toBeEnabled();
  }
  async function transition(state: string, reason: string) {
    await operation.selectOption("transition");
    await page.getByLabel("Destination").selectOption(state);
    await page
      .getByLabel(
        state === "resolved" ? "Resolution summary" : "Reason and evidence",
      )
      .fill(reason);
    await save(
      state === "resolved"
        ? "Resolve incident"
        : "Move to " + state.charAt(0).toUpperCase() + state.slice(1),
    );
  }
  await transition("acknowledged", "Taking the on-call handover");
  await operation.selectOption("assignment");
  await page
    .getByLabel("Reason and evidence")
    .fill("Handling the database investigation");
  await save("Assign responsibility");
  await transition("investigating", "Reviewing the correlated measurements");
  await operation.selectOption("snapshot");
  await save("Capture current evidence");
  await operation.selectOption("assessment");
  await page.getByLabel("Candidate service").selectOption("database");
  await page
    .getByLabel("Reason and evidence")
    .fill("Database saturation and caller errors coincide");
  await save("Record cause assessment");
  await operation.selectOption("note");
  await page
    .getByLabel("Investigation note", { exact: true })
    .fill("<b>Inspect pool utilization</b>");
  await save("Add investigation note");
  await expect(
    page.getByText(/<b>Inspect pool utilization<\/b>/),
  ).toBeVisible();
  await operation.selectOption("response");
  await page.getByLabel("Action title").fill("Reviewed database pool");
  await page.getByLabel("Target service").selectOption("database");
  await page
    .getByRole("combobox", { name: "Verification", exact: true })
    .selectOption("operator-reported");
  await page
    .getByLabel("Reason and evidence")
    .fill("Observed connection acquisition timeouts");
  await save("Record manual response");
  await transition("mitigating", "Monitoring restored traffic");
  for (const width of [320, 768, 1440, 1920, 2560]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Incident reflow " + width,
    ).toBe(true);
  }
  await page.setViewportSize({ width: 320, height: 800 });
  const light = page.getByRole("button", { name: "Use light theme" });
  if (await light.count()) await light.click();
  await page.getByRole("heading", { level: 1 }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("m6-mobile.png") });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page
    .getByRole("heading", { name: "Incident timeline" })
    .scrollIntoViewIfNeeded();
  await page
    .locator(".inc-history")
    .screenshot({ path: info.outputPath("m6-timeline.png") });
  await nav.getByRole("button", { name: "Monitoring", exact: true }).click();
  await page.getByRole("button", { name: "Restore traffic" }).click();
  await page.getByRole("button", { name: "database healthy" }).waitFor();
  // The operator must see a second real complete healthy interval after restore.
  await page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().includes("/simulation-runs/") &&
      r.request().postDataJSON()?.action === "tick",
    { timeout: 20000 },
  );
  await nav.getByRole("button", { name: "Incidents", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Incident timeline" }),
  ).toBeVisible();
  await transition(
    "resolved",
    "Two complete healthy observations corroborate recovery",
  );
  await page.locator(".inc-head").scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("m6-resolution.png") });
  await operation.selectOption("postmortem");
  await page.getByLabel("Review stage").selectOption("final");
  for (const [field, value] of Object.entries({
    "Incident summary": "Checkout requests slowed during database saturation",
    "Contributing factors": "Connection pool saturation and caller delays",
    "Lessons learned": "Inspect pool measurements alongside failing spans",
    "Preventive follow-up": "Review pool alerts with the database owner",
  }))
    await page.getByLabel(field, { exact: true }).fill(value);
  await save("Write postmortem");
  const review = page.locator("section.inc-panel").filter({
    has: page.getByRole("heading", { name: "Postmortem", exact: true }),
  });
  await expect(review).toContainText("Checkout requests slowed");
  await review.screenshot({ path: info.outputPath("m6-postmortem.png") });
  await operation.selectOption("follow_up");
  await page
    .getByLabel("Follow-up title")
    .fill("Review connection pool limits");
  await page
    .getByLabel("Reason and evidence")
    .fill("Check thresholds against the captured pool evidence");
  await save("Create follow-up action");
  await expect(
    page.getByRole("heading", { name: "Open follow-up actions" }),
  ).toBeVisible();
  await operation.selectOption("completed");
  await page
    .getByLabel("Reason and evidence")
    .fill("Reviewed proposed thresholds in the postmortem");
  await save("Complete follow-up action");
  await expect(
    page.getByRole("heading", { name: "Open follow-up actions" }),
  ).toHaveCount(0);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON report" }).click();
  expect((await download).suggestedFilename()).toMatch(/^INC-.*\.json$/);
  await page.getByRole("button", { name: "Back to queue" }).click();
  await expect(page.getByLabel("Response analytics")).toContainText(
    "1 completed",
  );
  await page
    .getByLabel("Response analytics")
    .screenshot({ path: info.outputPath("m6-analytics.png") });
  expect(errors).toEqual([]);
  await page.getByText("Create incident", { exact: true }).click();
  await page.getByLabel("Title", { exact: true }).fill("Checkout review");
  await page
    .getByLabel("Description", { exact: true })
    .fill("Observed a delayed checkout call");
  await page.getByRole("button", { name: "Save incident" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Checkout review" }),
  ).toBeVisible();
});
