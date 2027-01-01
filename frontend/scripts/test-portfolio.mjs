import { chromium, expect } from "@playwright/test";
import console from "node:console";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import process from "node:process";
import { once } from "node:events";
import { setTimeout as delay } from "node:timers/promises";
import { startPreview } from "./portfolio.mjs";
/* global fetch, window, document, chrome, devicePixelRatio, innerWidth, performance, PerformanceObserver */
const output = resolve("../.local/replay-check/portfolio-verified");
mkdirSync(output, { recursive: true });
const notice = "Recorded simulator replay · No live backend";
const scenarios = [
  "database_pool_exhaustion",
  "cpu_saturation",
  "memory_pressure",
].map((k) => JSON.parse(readFileSync("portfolio/evidence/" + k + ".json")));
const views = [
  "Overview",
  "Topology",
  "Traces",
  "Investigation",
  "Predictions",
  "Recovery",
  "Provenance",
];
const results = {};
const server = startPreview(0);
await once(server, "listening");
const sample = "http://127.0.0.1:" + server.address().port + "/";
async function run(name) {
  const edge = name === "Edge";
  const config = edge
    ? { channel: "msedge" }
    : {
        executablePath:
          process.env.SENTINEL_TEST_BROWSER_PATH ||
          "C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe",
      };
  const ctx = await chromium.launchPersistentContext("", {
    ...config,
    headless: true,
    viewport: null,
    args: ["--force-device-scale-factor=1", "--window-size=1440,900"],
    reducedMotion: "reduce",
    colorScheme: "light",
    serviceWorkers: "block",
  });
  try {
    const page = await ctx.newPage();
    await page.bringToFront();
    const errors = [],
      requests = new Set(),
      times = [],
      zooms = [];
    page.setDefaultTimeout(9000);
    const b = (title) => page.getByRole("button", { name: title, exact: true });
    const open = async (view) => {
      await b(view).click();
      await expect(b(view)).toHaveAttribute("aria-current", "page");
    };
    const slider = page.getByRole("slider", { name: "Replay timeline" });
    const snap = async (id) =>
      page.screenshot({
        path: resolve(output, name + "-" + id + ".png"),
        animations: "disabled",
      });
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text().slice(0, 180));
    });
    page.on("response", (r) => {
      if (!r.ok()) errors.push("status " + r.status());
    });
    await page.route("**/*", (route) => {
      const req = route.request(),
        url = req.url();
      if (
        !url.startsWith(sample) ||
        !/^$|^assets\/[\w-]+\.(js|woff2|css)$/.test(url.slice(sample.length)) ||
        req.method() !== "GET"
      ) {
        errors.push("unexpected request");
        return route.abort();
      }
      requests.add(url.slice(sample.length));
      return route.continue();
    });
    await page.addInitScript(() => {
      window.shift = 0;
      new PerformanceObserver((entries) => {
        for (const item of entries.getEntries())
          if (!item.hadRecentInput) window.shift += item.value;
      }).observe({ type: "layout-shift", buffered: true });
      new PerformanceObserver((entries) => {
        window.largest = entries.getEntries().at(-1).startTime;
      }).observe({ type: "largest-contentful-paint", buffered: true });
    });
    async function layout(where) {
      const check = await page.evaluate(() => {
        const visible = document
          .querySelector(".notice")
          .getBoundingClientRect();
        return {
          extra: document.documentElement.scrollWidth - innerWidth,
          bar: visible.top >= 0 && visible.bottom <= window.innerHeight,
          clipped: [
            ...document.querySelectorAll(
              "button,h1,h2,h3,.metric .row,header,main,.comparison,.controls,.at,.node span,.titleLine,summary",
            ),
          ]
            .filter(
              (n) => n.clientWidth > 0 && n.scrollWidth > n.clientWidth + 2,
            )
            .map((e) => e.tagName + "." + e.className),
          icons: [...document.querySelectorAll(".node svg")].filter(
            (n) => n.getBoundingClientRect().width > 20,
          ).length,
        };
      });
      if (check.extra || !check.bar || check.clipped.length || check.icons)
        errors.push(where + " " + JSON.stringify(check));
      await expect(page.locator(".notice")).toHaveText(notice);
      await expect(page.getByRole("status")).toContainText("interval");
    }
    for (let n = 0; n < 5; n++) {
      const response = await page.goto(sample);
      expect(response.headers()["content-security-policy"]).toContain(
        "connect-src 'none'",
      );
      expect(response.headers()["x-frame-options"]).toBe("DENY");
      await slider.waitFor();
      const ready = await page.evaluate(async () => {
        await document.fonts.ready;
        return performance.now();
      });
      await delay(300);
      times.push(
        await page.evaluate(
          (ready) => ({
            ready: Math.round(ready),
            load: Math.round(
              performance.getEntriesByType("navigation")[0].loadEventEnd,
            ),
            paint: Math.round(
              performance.getEntriesByName("first-contentful-paint")[0]
                ?.startTime,
            ),
            lcp: Math.round(window.largest),
            shift: window.shift,
          }),
          ready,
        ),
      );
    }
    expect(requests.size).toBe(5);
    await ctx.setOffline(true);
    console.log(name, "load measurements", times);
    await page.setViewportSize({ width: 1440, height: 900 });
    await snap("overview");
    await page.keyboard.press("Tab");
    await expect(page.getByText("Skip to replay")).toBeFocused();
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(page.getByLabel("Select scenario")).toBeFocused();
    await b("Reset replay").press("Enter");
    await expect(slider).toHaveValue("0");
    await slider.press("ArrowRight");
    await expect(slider).toHaveValue("1");
    await b("Play replay").press("Space");
    await expect(slider).toHaveValue("2");
    await b("Pause replay").press("Enter");
    await slider.press("End");
    await expect(b("Next interval")).toBeDisabled();
    await b("Previous interval").click();
    await expect(slider).toHaveValue("22");
    await b("Play replay").press("Enter");
    await expect(slider).toHaveValue("23");
    await expect(b("Play replay")).toBeVisible();
    let citations = 0;
    for (const r of scenarios) {
      console.log(name, r.key);
      await open("Overview");
      await page.getByLabel("Select scenario").selectOption(r.key);
      await slider.press("Home");
      for (const [step, sample] of r.samples.entries()) {
        if (step) await slider.press("ArrowRight");
        await expect(slider).toHaveValue(String(step));
        await expect(page.locator(".metric").first()).toContainText(
          sample.latency.toFixed(2),
        );
        await expect(page.locator(".metric").nth(2)).toContainText(
          sample.score.toFixed(3),
        );
        await expect(page.locator(".notice")).toHaveText(notice);
      }
      await page.locator(".chapters button").nth(2).click();
      await expect(slider).toHaveValue("16");
      await expect(page.locator(".metric").first()).toContainText(
        r.samples[16].latency.toFixed(2),
      );
      for (let j = 0; j < 4; j++) {
        await page.locator(".metric").nth(j).click();
        await page.locator(".plot input").press("ArrowLeft");
        await expect(slider).toHaveValue(String(15 - j));
      }
      await page.locator(".chapters button").nth(2).click();
      await open("Topology");
      await expect(page.locator(".node")).toHaveCount(11);
      await page.locator(".chips button").first().click();
      await expect(page.locator(".split")).toContainText(
        Object.values(r.paths)[0].join(" → "),
      );
      await open("Traces");
      await expect(page.locator("button.water")).toHaveCount(11);
      await b("Errors only").click();
      await page
        .locator("button.water")
        .filter({ hasText: r.service })
        .first()
        .click();
      await expect(page.locator(".inset")).toContainText(
        r.samples[16].trace.find((s) => s.service === r.service).log,
      );
      await open("Investigation");
      const refs = page.locator(".citation");
      await expect(refs).toHaveCount(r.report.claims.length);
      for (const [index, claim] of r.report.claims.entries()) {
        const item = refs.nth(index);
        await expect(item).toContainText(claim.text);
        await item.locator("summary").press("Enter");
        await expect(item.locator(".inset")).toBeVisible();
        await expect(item.locator(".inset")).toContainText(claim.title);
        citations++;
      }
      await page
        .getByRole("combobox", { name: "Evidence", exact: true })
        .selectOption({ label: "Runbook guidance" });
      await expect(refs.first()).toContainText("Runbook guidance");
      await open("Predictions");
      await expect(page.locator("main")).toContainText(
        r.samples[16].forecast["5"].toFixed(2) + " ms",
      );
      await b("Reset replay").click();
      await expect(page.locator("main")).toContainText("Insufficient history");
      await slider.press("End");
      await expect(page.locator("main")).toContainText("Outside run");
      await open("Recovery");
      await expect(page.locator("main")).toContainText("Synthetic reviewer");
      await expect(page.locator("main")).toContainText(r.action.digest);
      await expect(page.locator("button.comparison")).toHaveCount(5);
      await page.locator("button.comparison").nth(3).press("Enter");
      await expect(slider).toHaveValue("19");
      await expect(
        page.locator(".transition[aria-pressed=true]"),
      ).toContainText("Closed");
      await open("Provenance");
      await expect(page.locator("main")).toContainText(r.schema);
      await expect(page.locator("main")).toContainText(String(r.eventCount));
    }
    console.log(name, "scenario checks", citations, "citations");
    await page.getByLabel("Select scenario").selectOption(scenarios[0].key);
    for (const theme of ["light", "dark"]) {
      if (theme === "dark") await b("Use dark theme").click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const width of [1440, 1280, 1024, 768, 390, 320]) {
        await page.setViewportSize({ width, height: width < 500 ? 844 : 900 });
        for (const v of views) {
          await open(v);
          if (v === "Investigation")
            await page.locator("summary").last().click();
          await layout([name, theme, width, v].join(" "));
          if ([1440, 390].includes(width))
            await snap(theme + "-" + width + "-" + v);
        }
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    console.log("Layout checks", errors.slice(0, 6));
    const settings = await ctx.newPage();
    await ctx.setOffline(false);
    await settings.goto(
      edge ? "edge://settings/appearance" : "brave://settings/appearance",
    );
    await page.bringToFront();
    for (const factor of [1, 1.25, 1.5, 2]) {
      await settings.evaluate(
        (f) => chrome.settingsPrivate.setDefaultZoom(f),
        factor,
      );
      await expect
        .poll(() => page.evaluate(() => devicePixelRatio))
        .toBeCloseTo(factor, 2);
      const width = await page.evaluate(() => innerWidth);
      zooms.push({ factor, width });
      for (const v of views) {
        await open(v);
        await layout(name + " zoom " + factor + " " + v);
      }
    }
    await settings.evaluate(() => chrome.settingsPrivate.setDefaultZoom(1));
    console.log(name, zooms, errors.slice(0, 10));
    results[name] = {
      version: ctx.browser()?.version(),
      times,
      zooms,
      errors,
      citations,
      requests: [...requests],
    };
    writeFileSync(
      resolve(output, "measurements.json"),
      JSON.stringify(results, null, 2),
    );
    expect(errors).toEqual([]);
  } finally {
    await ctx.close();
  }
}
try {
  for (const route of [
    ".env",
    "api/v1/ready",
    "vercel.json",
    "frontend/package.json",
    "assets/x.js.map",
  ])
    expect((await fetch(sample + route)).status).toBe(404);
  for (const name of ["Edge", "Brave"]) await run(name);
} finally {
  server.close();
}
