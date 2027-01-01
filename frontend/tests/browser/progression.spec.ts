import { expect, test } from "@playwright/test";

test.use({ trace: "off" });

test("advance continuously across all prediction views and reconcile interrupted writes", async ({
  page,
}, info) => {
  const end = process.env.SENTINEL_EXTENDED_RUN === "1" ? 36 : 8;
  test.setTimeout(end * 9000 + 60000);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const receipt = page.getByTestId("prediction-step");
  await page.goto("/auth/login");
  await button("Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await page.getByLabel("Traffic profile").selectOption("burst");
  await expect(page.getByLabel("Random seed")).toHaveValue("42");
  const start = Date.now();
  const initial = page.waitForResponse(
    (r) => r.url().endsWith("/simulation-runs") && r.status() === 201,
  );
  await button("Start traffic").click();
  const run = await (await initial).json();
  await expect(button("Activate fault")).toBeVisible();
  await button("Predictions").click();
  const panels = [
    "Risk & forecasts",
    "Drift monitoring",
    "Model performance",
    "Model registry",
  ];
  const samples: number[] = [];
  const times: number[] = [];
  for (let step = 1; step <= end; step++) {
    const panel = panels[(step - 1) % 4]!;
    await button(panel).focus();
    await page.keyboard.press("Enter");
    const read = page.waitForResponse(
      async (r) => {
        if (!r.url().includes("/predictions?") || r.status() !== 200)
          return false;
        const data = await r.json();
        return data.items[0]?.at === run.started + step * 5;
      },
      { timeout: 16000 },
    );
    const data = await (await read).json();
    samples.push(data.age);
    times.push(Date.now() - start);
    expect(data.age).toBeLessThan(10);
    expect(data.status).toBe(step < 5 ? "insufficient" : "scored");
    await expect(receipt).toContainText(
      "running · Step " + step + " · Latest receipt",
    );
    await expect(page.getByText(/Historical values only/)).toHaveCount(0);
    if (step === 4) {
      await button("Monitoring").click();
      await expect(page.getByText(/burst traffic · Step 4/)).toBeVisible();
      await button("Predictions").click();
    }
  }
  console.log("M8 session", JSON.stringify({ end, panels, times, samples }));
  // Simulate a short outage spanning both the write response and the first reconciliation read.
  await page.route(
    "**/telemetry/catalog?**",
    (route) => route.fulfill({ status: 503, json: {} }),
    { times: 1 },
  );
  // A response lost after commit must not replay the previous version.
  await page.route(
    "**/simulation-runs/*",
    async (route) => {
      const saved = await route.fetch();
      expect(saved.status()).toBe(200);
      await route.fulfill({ status: 503, json: {} });
    },
    { times: 1 },
  );
  await expect(page.getByText(/Simulator update interrupted/)).toBeVisible({
    timeout: 12000,
  });
  await expect(receipt).toContainText(
    "updates interrupted · Step " + (end + 1),
  );
  await expect(page.getByText(/Historical values only/)).toBeVisible();
  await expect(receipt).toContainText("running · Step " + (end + 2), {
    timeout: 14000,
  });
  await expect(page.getByText(/Historical values only/)).toHaveCount(0);
  const injected = async () => {
    await page.route(
      "**/simulation-runs/*",
      (r) =>
        r.fulfill({
          status: 429,
          headers: { "X-Incident-Reason": "telemetry_storage" },
          json: {},
        }),
      { times: 1 },
    );
  };
  await injected();
  await expect(page.getByText(/Telemetry storage is full/)).toBeVisible({
    timeout: 12000,
  });
  await page.setViewportSize({ width: 320, height: 720 });
  await expect(receipt).toContainText("updates interrupted");
  await page.screenshot({
    path: info.outputPath("m8-blocked.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await expect(
    page.waitForRequest("**/simulation-runs/*", { timeout: 6500 }),
  ).rejects.toThrow(/Timeout/);
  await button("Refresh").click();
  await expect(receipt).toContainText("running · Step " + (end + 3), {
    timeout: 13000,
  });
  await button("Simulator controls").click();
  await button("Stop").click();
  await expect(button("Start traffic")).toBeVisible();
  await button("Predictions").click();
  await expect(page.getByText(/Stale forecast/)).toBeVisible();

  // Display the real boundary from the disposable API test without filling the browser fixture.
  await page.route(
    "**/telemetry/catalog?**",
    async (route) => {
      const response = await route.fetch();
      const catalog = await response.json();
      await route.fulfill({
        response,
        json: { ...catalog, capacity: { ...catalog.capacity, remaining: 67 } },
      });
    },
    { times: 1 },
  );
  await button("Refresh").click();
  await expect(
    page.getByText(/67 event slots remain. Starting traffic needs 90/),
  ).toBeVisible();
  await button("Simulator controls").click();
  await expect(button("Start traffic")).toBeDisabled();
  await button("Refresh").click();
  await expect(button("Start traffic")).toBeEnabled();
});
