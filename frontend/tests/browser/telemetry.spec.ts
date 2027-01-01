import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test.use({ trace: "off" });

test("isolated operator follows a database pool fault through health, metrics, logs and recovery", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/auth/login");
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  const open = page.getByRole("link", { name: "Open operational overview" });
  let deliver!: () => void;
  const pending = new Promise<void>((resolve) => {
    deliver = resolve;
  });
  await page.route(
    "**/overview?**",
    async (route) => {
      await pending;
      await route.continue();
    },
    { times: 1 },
  );
  await open.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Loading telemetry/)).toBeVisible();
  deliver();
  await expect(page.getByText("No matching logs.")).toBeVisible();
  for (const width of [1920, 2560]) {
    await page.setViewportSize({ width, height: 1080 });
    const widths = await page.locator("#main").evaluate((el) => ({
      main: el.clientWidth,
      available: el.parentElement!.clientWidth,
      overflows: document.documentElement.scrollWidth > innerWidth,
    }));
    expect
      .soft(widths.main, "monitor width at " + width)
      .toBe(widths.available);
    expect(widths.overflows).toBe(false);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  const start = Date.now();
  await page.getByRole("button", { name: "Start traffic" }).click();
  await expect(
    page.getByRole("button", { name: "database healthy" }),
  ).toBeVisible();
  console.log("Start traffic to rendered health (ms)", Date.now() - start);
  await page.getByText("Step 1", { exact: false }).waitFor({ timeout: 15000 });
  await page.getByRole("button", { name: "Activate fault" }).click();
  await page.getByRole("button", { name: "database degraded" }).click();
  await page.getByRole("button", { name: /Pool utilization/ }).click();
  await page
    .getByRole("combobox", { name: "Severity", exact: true })
    .selectOption("error");
  const detail = page
    .locator(".log-rows details")
    .filter({ hasText: "Connection acquisition timed out" })
    .first();
  await detail.locator("summary").click();
  await expect(detail.getByText(/database.request/)).toBeVisible();
  await expect(detail.getByText("Trace ID", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const detection = page.getByRole("region", { name: "Anomaly detection" });
  await expect(detection.getByText(/Open alert/)).toBeVisible();
  await page.setViewportSize({ width: 2560, height: 1080 });
  const plotFraction = await detection.locator("svg").evaluate((el) => {
    const svg = el as SVGSVGElement;
    return (
      (svg.viewBox.baseVal.width * svg.getScreenCTM()!.a) /
      svg.getBoundingClientRect().width
    );
  });
  expect(plotFraction).toBeCloseTo(1, 2);
  for (const width of [320, 768, 1440, 1920, 2560]) {
    await page.setViewportSize({ width, height: 900 });
    await expect
      .poll(() =>
        detection.locator(".score-chart svg").evaluate((node) => {
          const svg = node as SVGSVGElement;
          return (
            Math.abs(svg.getScreenCTM()!.a - 1) < 0.01 &&
            svg.clientHeight === 104 &&
            svg.clientWidth === svg.parentElement!.clientWidth &&
            getComputedStyle(svg.querySelector("text")!).fontSize === "12px"
          );
        }),
      )
      .toBe(true);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  const observation = detection
    .locator(".evidence-list details")
    .filter({ hasText: /critical · score/ })
    .first();
  await observation.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(observation.getByText(/Isolation Forest score/)).toBeVisible();
  await expect(observation.getByRole("table")).toContainText("Mean latency");
  await detection.getByText("Model and held-out evaluation").click();
  await expect(detection.getByText(/Simulated held-out F1/)).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  if (await page.getByRole("button", { name: "Use dark theme" }).count())
    await page.getByRole("button", { name: "Use dark theme" }).click();
  await page.screenshot({
    path: info.outputPath("m3-monitor-dark.png"),
    fullPage: true,
  });
  await detection.screenshot({
    path: info.outputPath("m4-detection-dark.png"),
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Use light theme" }).click();
  await page.screenshot({
    path: info.outputPath("m3-monitor-mobile.png"),
    fullPage: true,
  });
  await detection.screenshot({
    path: info.outputPath("m4-detection-mobile.png"),
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(
    await page
      .getByRole("button", { name: "Refresh", exact: true })
      .evaluate((el) => getComputedStyle(el).transitionDuration),
  ).toBe("0s");
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await page.getByRole("button", { name: "Restore traffic" }).click();
  await expect(detection.getByText(/Recovered alert/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "database healthy" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(page.getByText("stopped", { exact: true })).toBeVisible();
  await expect(
    page.getByText(/Current metrics, logs and service health/),
  ).toBeVisible();
  await expect(detection.getByText(/min of simulation time/)).toBeVisible();
  await expect(
    page.getByText("Connection acquisition timed out", { exact: true }).first(),
  ).toBeVisible();
  await page.context().setOffline(true);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Telemetry unavailable");
  await page.context().setOffline(false);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "database healthy" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Start traffic" }).click();
  const history = detection.getByRole("combobox", {
    name: "Detection history",
  });
  await history.selectOption({ index: 1 });
  await expect(detection.getByText(/Recovered alert/)).toBeVisible();
  await expect(detection.locator(".evidence-list")).toContainText("critical");
  expect(errors).toEqual([]);
});

test("private operator imports application logs and downloads scoped observations", async ({
  page,
}) => {
  const folder = process.env.SENTINEL_BROWSER_FIXTURE;
  if (!folder || !/^sentinel-browser-[\w-]+$/.test(folder))
    throw new Error("Missing test issuer");
  const fixture = JSON.parse(
    readFileSync(join(tmpdir(), folder, "provider.json"), "utf8"),
  )[4];
  await page.route("https://identity.invalid/auth/v1/token**", (route) =>
    route.fulfill({ json: fixture }),
  );
  await page.goto("/auth/login");
  await page.getByLabel("Email address").fill("test@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Workspace name").fill("Import test");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  const wid = new URL(page.url()).searchParams.get("w");
  await page
    .getByRole("combobox", { name: "Environment" })
    .selectOption("application");
  // Both environments have the same summary. Wait for the replacement
  // disclosure before opening it, even when the route has already changed.
  const fileInput = page.getByLabel(/Application events/);
  await expect(fileInput).toBeAttached();
  await page.getByText("Import and export", { exact: true }).click();
  await expect(fileInput).toBeVisible();
  const message = "<b>literal deployment message</b>";
  const body = {
    events: [
      {
        workspace_id: wid,
        environment_id: "application",
        service_id: "sentinel-api",
        event_id: randomUUID(),
        occurred_at: new Date().toISOString(),
        payload: { type: "log", message },
      },
    ],
  };
  await fileInput.setInputFiles({
    name: "events.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(body)),
  });
  await page
    .getByRole("button", { name: "Import events", exact: true })
    .click();
  await expect(page.getByText("1 accepted · 0 duplicates.")).toBeVisible();
  await expect(page.locator(".log-rows summary span")).toHaveText(message);
  expect(await page.locator(".log-rows summary span b").count()).toBe(0);
  const download = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Download observation page 1" })
    .click();
  const file = await (await download).path();
  const saved = JSON.parse(readFileSync(file, "utf8"));
  expect(saved.events.map((e: { event_id: string }) => e.event_id)).toEqual([
    body.events[0]!.event_id,
  ]);
});
