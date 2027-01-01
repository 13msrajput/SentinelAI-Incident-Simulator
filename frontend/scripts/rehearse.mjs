// Use the built client with synthetic origins. Fulfill every request locally.
import assert from "node:assert/strict";
import { Buffer } from "node:buffer";
import console from "node:console";
import { readFileSync } from "node:fs";
import { request } from "node:http";
import { join } from "node:path";
import process from "node:process";
import { URL } from "node:url";
import { chromium } from "@playwright/test";

const [directory, port] = process.argv.slice(2);
const web = "https://sentinel-rehearsal.vercel.app";
const api = "https://sentinel-rehearsal.onrender.com";
assert(/^\d{1,5}$/.test(port));
const manifest = JSON.parse(
  readFileSync(join(directory, "vercel.json"), "utf8"),
);
const headers = Object.fromEntries(
  manifest.headers[0].headers.map(({ key, value }) => [key, value]),
);
const html = readFileSync(join(directory, "index.html"), "utf8");
assert(
  html.includes(api) &&
    html.includes("https://abcdefghijklmnopqrst.supabase.co"),
);

function bridge(req, url) {
  const input = req.headers();
  const body = req.postDataBuffer();
  const headers = { host: url.host, origin: web };
  for (const key of [
    "authorization",
    "content-type",
    "access-control-request-method",
    "access-control-request-headers",
  ]) {
    if (input[key]) headers[key] = input[key];
  }
  if (body) headers["content-length"] = String(body.length);
  return new Promise((resolve, reject) => {
    const client = request(
      {
        hostname: "127.0.0.1",
        port,
        method: req.method(),
        path: url.pathname + url.search,
        headers,
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () =>
          resolve({
            status: res.statusCode,
            headers: res.headers,
            body: Buffer.concat(chunks),
          }),
        );
        res.on("error", reject);
      },
    );
    client.on("error", reject);
    client.end(body);
  });
}

async function sample(width, theme) {
  const browser = await chromium.launch({
    executablePath: process.env.SENTINEL_TEST_BROWSER_PATH,
    channel: process.env.SENTINEL_TEST_BROWSER_PATH ? undefined : "chromium",
  });
  try {
    const ctx = await browser.newContext({
      viewport: { width, height: 900 },
      colorScheme: theme,
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    const errors = [];
    let calls = 0;
    await ctx.route("**/*", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.origin === web) {
        if (
          url.pathname.startsWith("/assets/") &&
          /^\/assets\/[\w.-]+$/.test(url.pathname)
        )
          return route.fulfill({
            path: join(directory, url.pathname.slice(1)),
            headers,
          });
        return route.fulfill({ contentType: "text/html", body: html, headers });
      }
      if (url.origin === api && url.pathname.startsWith("/api/v1/")) {
        calls++;
        const response = await bridge(req, url);
        if (response.status >= 400) errors.push(response.status);
        assert.equal(response.headers["access-control-allow-origin"], web);
        return route.fulfill(response);
      }
      errors.push("unexpected destination");
      return route.abort();
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(14000);
    page.on("pageerror", () => errors.push("render error"));
    const button = (name) => page.getByRole("button", { name, exact: true });
    let start = Date.now();
    await page.goto(web + "/auth/login");
    const demo = button("Enter demo workspace");
    await demo.waitFor();
    const login = Date.now() - start;
    await page.getByText(/Use simulated data only/).waitFor();
    await demo.focus();
    await page.keyboard.press("Enter");
    const open = page.getByRole("link", { name: "Open operational overview" });
    await open.waitFor();
    calls = 0;
    start = Date.now();
    await open.click();
    await page.getByText("No matching logs.").waitFor();
    const overview = Date.now() - start;
    const entryReads = calls;
    const overflow = await page.evaluate(
      () =>
        globalThis.document.documentElement.scrollWidth - globalThis.innerWidth,
    );
    start = Date.now();
    await button("Start traffic").click();
    await button("database healthy").waitFor();
    await page.locator(".trend-axis circle").first().waitFor();
    const chart = Date.now() - start;
    assert.equal(await page.locator("html").getAttribute("data-theme"), theme);
    if (process.env.SENTINEL_REHEARSAL_CAPTURE === "1") {
      await page.screenshot({ path: `.local/m12/overview-${width}.png` });
    }
    console.log(
      JSON.stringify({
        width,
        theme,
        login,
        overview,
        entryReads,
        chart,
        overflow,
        errors,
      }),
    );
    assert(overflow <= 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

for (const width of [1440, 1440, 1440, 375]) {
  await sample(width, width === 375 ? "light" : "dark");
}
