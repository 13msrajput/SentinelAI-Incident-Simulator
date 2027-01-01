import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
test.use({ trace: "off" });

test("follow live pressure, inspect a forecast and recover from an outage", async ({
  page,
}, info) => {
  test.setTimeout(100000);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/auth/login");
  await button("Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Predictions").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("No simulator run")).toBeVisible();
  await button("Open monitoring").click();
  await page.getByLabel("Traffic profile").selectOption("burst");
  await button("Start traffic").click();
  await expect(button("Activate fault")).toBeVisible();
  await button("Predictions").click();
  await expect(page.getByText(/Insufficient evidence/)).toBeVisible();
  await page.route(
    "**/predictions?**",
    (r) => r.fulfill({ status: 503, json: {} }),
    { times: 1 },
  );
  await button("Refresh").click();
  await button("Retry").click();
  await expect(page.getByText(/Insufficient evidence/)).toBeVisible();
  if (await button("Use dark theme").count())
    await button("Use dark theme").click();
  await expect(page.getByText("High risk", { exact: true })).toBeVisible({
    timeout: 48000,
  });
  await expect(page.getByText("19.40 req/s", { exact: true })).toBeVisible();
  const evidence = page
    .locator(".risk")
    .filter({ hasText: "Traffic pressure" })
    .locator("summary");
  await evidence.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".risk details[open]")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath("m8-forecast.png"),
    fullPage: true,
  });
  await button("Drift monitoring").click();
  await expect(page.getByText("Need 20 samples").first()).toBeVisible();
  await page.setViewportSize({ width: 820, height: 1024 });
  await expect(page.locator("body")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("m8-drift.png"),
    fullPage: true,
  });
  await button("Model registry").click();
  await expect(page.getByText("Read only", { exact: true })).toBeVisible();
  await expect(button("Validate outlook-2")).toHaveCount(0);
  await button("Model performance").click();
  await expect(page.getByText(/missed/).first()).toBeVisible();
  await page.getByLabel("Forecast metric").selectOption("5");
  await expect(
    page.getByRole("region", { name: "Pool utilization errors" }),
  ).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({
    path: info.outputPath("m8-performance.png"),
    fullPage: true,
  });
  await button("Risk & forecasts").click();
  await button("Simulator controls").click();
  await button("Pause").click();
  await expect(button("Resume")).toBeVisible();
  await button("Predictions").click();
  await expect(page.getByText(/Stale forecast/)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Use light theme").click();
  await expect(page.locator(".outlook svg")).toBeVisible();
  expect(
    await page
      .locator(".outlook svg")
      .evaluate((el) => el.getBoundingClientRect().width),
  ).toBeGreaterThan(260);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(
    await page.evaluate(
      () => matchMedia("(prefers-reduced-motion: reduce)").matches,
    ),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("m8-mobile.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 320, height: 720 });
  await page
    .getByRole("combobox", { name: "Metric", exact: true })
    .selectOption("0");
  const plot = page.locator(".outlook svg");
  expect(
    await plot.evaluate((el) => {
      const labels = Array.from(
        el.querySelectorAll("text"),
        (t) => t.getBoundingClientRect().right,
      );
      return (
        Math.max(...labels) <
        el.querySelector("circle")!.getBoundingClientRect().left
      );
    }),
  ).toBe(true);
  await page.getByText("View measurements and forecast values").click();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await button("Model performance").click();
  await expect(page.getByText(/missed/).first()).toBeVisible();
  await page.getByText("Confusion matrix and calibration").last().click();
  const calibration = page.getByRole("region", {
    name: "Calibration by score band",
  });
  await calibration.focus();
  await page.screenshot({
    path: info.outputPath("m8-calibration.png"),
    fullPage: true,
  });
  await expect(calibration).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect
    .poll(() =>
      calibration.evaluate(
        (el) => el.scrollLeft > 0 || el.clientWidth === el.scrollWidth,
      ),
    )
    .toBe(true);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("owner confirms validation, promotion and rollback", async ({
  page,
}, info) => {
  test.setTimeout(50000);
  const folder = process.env.SENTINEL_BROWSER_FIXTURE;
  if (!folder || !/^sentinel-browser-[\w-]+$/.test(folder))
    throw new Error("Missing disposable issuer");
  const sessions = JSON.parse(
    readFileSync(join(tmpdir(), folder, "provider.json"), "utf8"),
  );
  await page.route("https://identity.invalid/auth/v1/token**", (r) =>
    r.fulfill({ json: sessions[0] }),
  );
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/auth/login");
  await page.getByLabel("Email address").fill("operator@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  await button("Sign in").click();
  await page.getByLabel("Workspace name").fill("Release review");
  await button("Create workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Predictions").click();
  await button("Model registry").click();
  for (const [label, action] of [
    ["Validate outlook-2", "validate"],
    ["Promote outlook-2", "promote"],
    ["Roll back outlook-1", "rollback"],
  ] as const) {
    await button(label).click();
    await button("Confirm " + action).click();
    await expect(
      page.getByText(new RegExp("UTC · " + action + " ")),
    ).toBeVisible();
  }
  await expect(page.getByText(/Active release · outlook-1/)).toBeVisible();
  await page.screenshot({
    path: info.outputPath("m8-registry.png"),
    fullPage: true,
  });
});
