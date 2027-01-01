import { expect, test } from "@playwright/test";

test.use({ trace: "off" });
test("investigate a sampled fault, inspect its timing and revisit it after recovery", async ({
  page,
}, info) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/auth/login");
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  const nav = page.getByRole("navigation", { name: "Operational views" });
  const navRows = () =>
    nav
      .getByRole("button")
      .evaluateAll(
        (buttons) =>
          new Set(buttons.map((b) => b.getBoundingClientRect().top)).size,
      );
  await expect.poll(navRows).toBe(1);
  await page
    .getByRole("button", { name: "Infrastructure topology", exact: true })
    .click();
  await expect(page.getByText(/Insufficient evidence/)).toBeVisible();
  expect(await navRows()).toBe(1);
  await page.getByRole("button", { name: "Monitoring", exact: true }).click();
  await page.getByRole("button", { name: "Start traffic" }).click();
  await page.getByRole("button", { name: "Activate fault" }).click();
  await page.getByRole("button", { name: "database degraded" }).click();
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const started = Date.now();
  await page
    .getByRole("link", { name: "Investigate this alert" })
    .first()
    .click();
  const graph = page.getByRole("region", { name: "Dependency topology" });
  const inspect = page.locator(".inv-inspector");
  await expect(
    inspect.getByRole("button", { name: "Source metric" }),
  ).toBeVisible();
  console.log("Alert to rendered candidate (ms)", Date.now() - started);
  await expect(inspect.locator(".rank-list li").first()).toContainText(
    "database",
  );
  await expect(
    graph.getByRole("button", { name: "Inspect database" }),
  ).toHaveAttribute("aria-pressed", "true");
  await graph.getByLabel("Find component").fill("absent");
  await expect(
    graph.getByText("No components match these filters."),
  ).toBeVisible();
  await graph.getByLabel("Find component").fill("");
  await graph.getByRole("button", { name: "Zoom in" }).click();
  await expect(graph.getByRole("button", { name: "Pan down" })).toBeEnabled();
  await graph.getByRole("button", { name: "Pan down" }).click();
  await expect(graph.getByRole("button", { name: "Pan up" })).toBeEnabled();
  await graph.getByRole("button", { name: "Fit view" }).click();
  await graph.getByRole("button", { name: "Inspect payment" }).focus();
  await page.keyboard.press("Enter");
  await expect(inspect.locator("h3").first()).toHaveText("payment");
  await graph.getByRole("button", { name: "Inspect database" }).click();
  await inspect.getByRole("button", { name: "Error log" }).click();
  await expect(
    page.getByRole("region", { name: "Source evidence" }),
  ).toContainText("Connection acquisition timed out");
  await page.getByRole("button", { name: "Close evidence" }).click();
  if (await page.getByRole("button", { name: "Use dark theme" }).count())
    await page.getByRole("button", { name: "Use dark theme" }).click();
  await page.evaluate(() => document.fonts.ready);
  const blast = page.getByRole("region", { name: "Blast radius" });
  await expect(blast).toContainText("degraded");
  await graph.screenshot({ path: info.outputPath("m5-topology.png") });
  await inspect.screenshot({ path: info.outputPath("m5-candidates.png") });
  await blast.screenshot({ path: info.outputPath("m5-impact.png") });
  for (const width of [320, 768, 1440, 1920, 2560]) {
    await page.setViewportSize({ width, height: 900 });
    await graph.getByRole("button", { name: "Fit view" }).click();
    expect(
      await graph.locator(".graph-scroll").evaluate((el) => {
        const box = el.getBoundingClientRect();
        const nodes = Array.from(el.querySelectorAll(".dep-node"));
        return (
          nodes.length === 11 &&
          nodes.every((n) => {
            const r = n.getBoundingClientRect();
            return (
              r.width > 0 &&
              r.left >= box.left + 3 &&
              r.top >= box.top + 3 &&
              r.right <= box.right - 3 &&
              r.bottom <= box.bottom - 3
            );
          }) &&
          el.scrollWidth <= el.clientWidth + 1 &&
          el.scrollHeight <= el.clientHeight + 1
        );
      }),
      "All nodes fit " + width,
    ).toBe(true);
    if (width >= 768) expect(await navRows()).toBe(1);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Topology reflow " + width,
    ).toBe(true);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  const startTrace = Date.now();
  await inspect.getByRole("button", { name: "Open associated trace" }).click();
  const waterfall = page.getByRole("region", { name: "Trace waterfall" });
  await waterfall
    .getByRole("button", { name: "database.request", exact: true })
    .click();
  await expect(waterfall.locator(".span-detail")).toContainText(
    "Connection acquisition timed out",
  );
  console.log("Candidate to selected trace span (ms)", Date.now() - startTrace);
  await expect(waterfall).toContainText("timing estimate");
  await waterfall
    .getByRole("button", { name: "Toggle children of payment.request" })
    .click();
  await expect(
    waterfall.getByRole("button", { name: "database.request", exact: true }),
  ).toHaveCount(0);
  await waterfall
    .getByRole("button", { name: "Toggle children of payment.request" })
    .click();
  await waterfall.screenshot({ path: info.outputPath("m5-waterfall.png") });
  await page.setViewportSize({ width: 320, height: 800 });
  await page.getByRole("button", { name: "Use light theme" }).click();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "Mobile waterfall",
  ).toBe(true);
  await waterfall.screenshot({
    path: info.outputPath("m5-waterfall-mobile.png"),
  });
  await page
    .getByRole("button", { name: "Infrastructure topology", exact: true })
    .click();
  await graph.screenshot({ path: info.outputPath("m5-topology-mobile.png") });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Monitoring", exact: true }).click();
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await page.getByRole("button", { name: "Restore traffic" }).click();
  await expect(
    page.getByRole("button", { name: "database healthy" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await page
    .getByRole("link", { name: "Investigate this alert" })
    .first()
    .click();
  await expect(blast).toContainText("degraded");
  await page.getByRole("button", { name: "Return to latest window" }).click();
  await expect(blast).toContainText("healthy");
  expect(errors).toEqual([]);
});
