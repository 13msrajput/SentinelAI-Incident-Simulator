import { expect, test } from "@playwright/test";

test.use({ trace: "off" });

test("a replacement run returns to the queue and cannot change the earlier incident's run", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const review = page.getByRole("region", { name: "Remediation review" });
  const selected = () => new URL(page.url()).searchParams.get("incident");
  async function startFault() {
    const started = page.waitForResponse(
      (response) =>
        response.url().endsWith("/simulation-runs") &&
        response.request().method() === "POST",
    );
    await button("Start traffic").click();
    const run = await (await started).json();
    await button("Activate fault").click();
    await button("database degraded").waitFor();
    return run.id as string;
  }
  await page.goto("/auth/login");
  await button("Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  const firstRun = await startFault();
  await button("Incidents").click();
  await button("database degradation").click();
  await button("Remediation").click();
  const oldIncident = selected();
  expect(oldIncident).toBeTruthy();
  await expect(review.getByText("Recommended", { exact: true })).toBeVisible();
  await button("Monitoring").click();
  await button("Stop").click();
  const newRun = await startFault();
  expect(newRun).not.toBe(firstRun);
  await page.getByRole("link", { name: "Remediation", exact: true }).click();
  // A hidden selection from the previous run must not bypass the queue.
  await expect(
    page.getByText("Select a simulator incident to review remediation."),
  ).toBeVisible();
  expect(selected()).toBeNull();
  const entries = page.locator(".inc-list article");
  await expect(entries).toHaveCount(2);
  const earlier = entries.filter({ hasText: "Earlier run" });
  const current = entries.filter({ hasText: "Current run" });
  await expect(current).toHaveCount(1);
  await expect(earlier).toHaveCount(1);
  await page.screenshot({ path: info.outputPath("run-queue.png") });
  await earlier.getByRole("button", { name: "database degradation" }).click();
  await expect(
    review.getByText("Original simulator run unavailable."),
  ).toBeVisible();
  await expect(
    review.getByText(/stays linked to its original run/),
  ).toBeVisible();
  expect(selected()).toBe(oldIncident);
  await expect(button("Request approval")).toHaveCount(0);
  await page.goBack();
  const next = page.waitForResponse(
    (r) => r.url().endsWith("/remediations") && r.request().method() === "GET",
  );
  await current.getByRole("button", { name: "database degradation" }).click();
  const preview = await (await next).json();
  await expect(review.getByText("Recommended", { exact: true })).toBeVisible();
  expect(selected()).not.toBe(oldIncident);
  expect(preview.recommendation.incident).toBe(selected());
  expect(preview.recommendation.run).toBe(newRun);
  await button("Dry run").click();
  await expect(button("Request approval")).toBeEnabled();
});
