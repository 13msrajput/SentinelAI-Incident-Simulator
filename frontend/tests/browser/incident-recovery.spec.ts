import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test.use({ trace: "off" });

test("private owner renews a session and resolves after a delayed investigation", async ({
  page,
}, info) => {
  test.setTimeout(155000);
  const folder = process.env.SENTINEL_BROWSER_FIXTURE;
  if (!folder || !/^sentinel-browser-[\w-]+$/.test(folder))
    throw new Error("Missing disposable fixture");
  const sessions = JSON.parse(
    readFileSync(join(tmpdir(), folder, "provider.json"), "utf8"),
  );
  let renewals = 0;
  await page.route("https://identity.invalid/auth/v1/token**", (route) => {
    const grant = new URL(route.request().url()).searchParams.get("grant_type");
    if (grant === "refresh_token") {
      renewals++;
      return route.fulfill({ json: sessions[6] });
    }
    return route.fulfill({ json: sessions[5] });
  });
  await page.clock.install();
  await page.goto("/auth/login");
  await page.getByLabel("Email address").fill("operator@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Sign in").click();
  await page.getByLabel("Workspace name").fill("Recovery test");
  await button("Create workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Start traffic").click();
  await expect(button("database healthy")).toBeVisible();
  await button("Activate fault").click();
  await expect(button("database degraded")).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Operational views" });
  const view = (name: string) =>
    nav.getByRole("button", { name, exact: true }).click();
  await view("Incidents");
  await button("database degradation").click();
  const operation = page.getByRole("combobox", {
    name: "Operation",
    exact: true,
  });
  const reason = page.getByLabel("Reason and evidence");
  const destination = page.getByLabel("Destination");
  async function submit(name: string) {
    const done = page.waitForResponse(
      (r) => r.url().endsWith("/commands") && r.request().method() === "POST",
    );
    await button(name).click();
    const response = await done;
    expect(response.status()).toBe(200);
    await expect(operation).toHaveValue("");
    await expect(operation).toBeEnabled();
    return response.json();
  }
  async function move(state: string) {
    await operation.selectOption("transition");
    await expect(destination).toHaveValue("");
    await destination.selectOption(state.toLowerCase());
    await reason.fill("Reviewed evidence for " + state);
    await submit("Move to " + state);
  }
  await move("Acknowledged");
  await operation.selectOption("assignment");
  await reason.fill("Taking the incident");
  await submit("Assign responsibility");
  await move("Investigating");
  await operation.selectOption("snapshot");
  const snapshot = await submit("Capture current evidence");
  await operation.selectOption("assessment");
  await page.getByLabel("Candidate service").selectOption("database");
  await reason.fill("Correlated database and gateway failures");
  await submit("Record cause assessment");
  await operation.selectOption("note");
  await page
    .getByLabel("Investigation note", { exact: true })
    .fill("Inspect the affected traces");
  await submit("Add investigation note");
  await move("Mitigating");
  await view("Infrastructure topology");
  await expect(
    page.getByRole("region", { name: "Dependency topology" }),
  ).toBeVisible();
  await view("Distributed traces");
  await expect(
    page.getByRole("heading", { name: "Trace explorer" }),
  ).toBeVisible();
  // Advance only the browser SDK clock. Recovery below uses real server receipt times.
  await page.clock.fastForward(905000);
  await view("Monitoring");
  await expect.poll(() => renewals).toBeGreaterThan(0);
  await button("Restore traffic").click();
  await expect(button("database healthy")).toBeVisible();
  await page.waitForResponse(
    (r) =>
      r.url().includes("/simulation-runs/") &&
      r.request().postDataJSON()?.action === "tick",
    { timeout: 20000 },
  );
  await view("Incidents");
  await expect(operation).toBeVisible();
  await operation.selectOption("response");
  await page.getByLabel("Action title").fill("Restored traffic");
  await page.getByLabel("Target service").selectOption("database");
  await page
    .getByRole("combobox", { name: "Verification", exact: true })
    .selectOption("operator-reported");
  await reason.fill("Observed healthy database responses after restoration");
  await submit("Record manual response");
  await operation.selectOption("transition");
  await destination.selectOption("investigating");
  await reason.fill("This draft belongs only to investigating");
  await destination.selectOption("resolved");
  const summary = page.getByLabel("Resolution summary");
  await expect(summary).toHaveValue("");
  const resolve = button("Resolve incident");
  await expect(resolve).toBeEnabled();
  await summary.fill("Checked recovery across the affected services");
  // Wait for the actual 30-second receipt deadline while the draft is open.
  await expect(page.getByText(/Health observations have expired/)).toBeVisible({
    timeout: 36000,
  });
  await expect(resolve).toBeDisabled();
  await page.setViewportSize({ width: 320, height: 820 });
  await expect
    .poll(() =>
      page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    )
    .toBe(true);
  await page
    .locator("form.inc-form")
    .screenshot({ path: info.outputPath("m6-stale.png") });
  await page.setViewportSize({ width: 1440, height: 900 });
  let collected = 0;
  page.on("response", (response) => {
    if (
      response.url().includes("/simulation-runs/") &&
      response.request().postDataJSON()?.action === "tick" &&
      response.ok()
    )
      collected++;
  });
  await button("Collect fresh observations").click();
  await expect(resolve).toBeEnabled({ timeout: 22000 });
  expect(collected).toBe(2);
  await expect(summary).toHaveValue(
    "Checked recovery across the affected services",
  );
  await page
    .locator("form.inc-form")
    .screenshot({ path: info.outputPath("m6-ready.png") });
  await operation.selectOption("snapshot");
  await expect(destination).toHaveCount(0);
  const fresh = await submit("Capture current evidence");
  expect(fresh.incident.status).toBe("mitigating");
  expect(fresh.latest_snapshot.recovery).toBe("verified");
  await operation.selectOption("transition");
  await destination.selectOption("resolved");
  await summary.fill("Two fresh intervals show recovery");
  const resolved = await submit("Resolve incident");
  expect(resolved.latest_snapshot.recovery).toBe("verified");
  await operation.selectOption("postmortem");
  await page.getByLabel("Review stage").selectOption("final");
  for (const label of [
    "Incident summary",
    "Contributing factors",
    "Lessons learned",
    "Preventive follow-up",
  ])
    await page
      .getByLabel(label, { exact: true })
      .fill("Database review · " + label);
  const review = await submit("Write postmortem");
  expect(review.postmortem.payload.stage).toBe("final");
  const download = page.waitForEvent("download");
  await button("Export JSON report").click();
  const report = JSON.parse(
    readFileSync(await (await download).path(), "utf8"),
  );
  expect(report.history[snapshot.snapshot_revision - 1].facts.snapshot).toEqual(
    snapshot.latest_snapshot,
  );
  expect(report.history.at(-1).facts.stage).toBe("final");
  const analytics = page.waitForResponse((r) =>
    r.url().endsWith("/incidents/analytics"),
  );
  await button("Back to queue").click();
  const metrics = await (await analytics).json();
  expect(metrics.acknowledge.count).toBe(1);
  expect(metrics.resolve.count).toBe(1);
  expect(metrics.resolve.mean_seconds).toBe(
    resolved.incident.resolved - resolved.incident.created,
  );
  console.log("Private fixture", {
    renewals,
    ack: metrics.acknowledge.mean_seconds,
    resolve: metrics.resolve.mean_seconds,
    review: review.postmortem.revision,
  });
  await view("Monitoring");
  await button("Stop").click();
  await expect(button("Start traffic")).toBeVisible();
  await view("Incidents");
  await button("database degradation").click();
  await expect(
    page
      .getByText("Database review · Incident summary", { exact: false })
      .first(),
  ).toBeVisible();
  await expect(
    page.getByText("Captured evidence r" + snapshot.snapshot_revision, {
      exact: true,
    }),
  ).toBeVisible();
  let configRetries = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/auth/config")) configRetries++;
  });
  await page.route("**/incidents/*/commands", (route) =>
    route.fulfill({ status: 401, json: {} }),
  );
  await operation.selectOption("transition");
  await destination.selectOption("closed");
  await reason.fill("Attempt with expired session");
  await button("Move to Closed").click();
  await expect(
    page.getByRole("link", { name: "Open account access" }),
  ).toBeVisible();
  await expect(page.getByText(/Your session ended/)).toBeVisible();
  expect(configRetries).toBe(0);
});
