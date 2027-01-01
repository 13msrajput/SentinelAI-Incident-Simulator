import { expect, test, type Page } from "@playwright/test";

test.use({ trace: "off" });

async function enter(page: Page) {
  await page.goto("/auth/login");
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await expect(page.getByText("No matching logs.")).toBeVisible();
}

test("two isolated tabs coordinate a rate pause and never replay the rejected resume", async ({
  context,
  page,
}, info) => {
  test.setTimeout(50000);
  const second = await context.newPage();
  const button = (tab: Page, name: string) =>
    tab.getByRole("button", { name, exact: true });
  let models = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/detection/model")) models++;
  });
  await Promise.all([enter(page), enter(second)]);
  await second.setViewportSize({ width: 390, height: 844 });
  await page.bringToFront();
  await button(page, "Start traffic").click();
  await expect(button(page, "database healthy")).toBeVisible();
  await button(page, "Pause").click();
  await expect(button(page, "Resume")).toBeEnabled();
  await expect(button(second, "Start traffic")).toBeEnabled();
  await expect.poll(() => models).toBe(2);
  await button(page, "Console settings").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(button(page, "Console settings")).toBeFocused();
  expect(models).toBe(2);

  let requests = 0;
  await page.route("**/simulation-runs/*", async (route) => {
    requests++;
    await route.fulfill({
      status: 429,
      headers: { "X-Incident-Reason": "request_rate", "Retry-After": "3" },
      json: {},
    });
  });
  await button(page, "Resume").focus();
  await page.keyboard.press("Enter");
  for (const tab of [page, second]) {
    const notice = tab
      .getByRole("status")
      .filter({ hasText: "Automatic updates paused" });
    await expect(notice).toBeVisible();
    await expect(notice).toHaveAttribute("aria-atomic", "true");
    await expect(button(tab, "Refresh")).toBeDisabled();
    expect(
      await tab.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      ),
    ).toBeLessThanOrEqual(1);
  }
  await page.screenshot({ path: info.outputPath("paused.png") });
  await second.screenshot({ path: info.outputPath("mobile.png") });
  for (const tab of [page, second]) {
    await expect(
      tab.getByRole("status").filter({ hasText: "Select Refresh" }),
    ).toBeVisible();
    await button(tab, "Refresh").focus();
    await tab.keyboard.press("Enter");
    await expect(tab.getByText(/No command will be repeated/)).toHaveCount(0);
  }
  await expect(button(second, "Start traffic")).toBeEnabled();
  await expect(button(page, "Resume")).toBeEnabled();
  expect(requests).toBe(1);
  await page.unroute("**/simulation-runs/*");
  await button(page, "Resume").click();
  await button(page, "Stop").click();
  await expect(button(page, "Start traffic")).toBeEnabled();
});

test("terminal expiry clears the dashboard and cancels collection", async ({
  page,
}) => {
  await enter(page);
  const start = page.getByRole("button", { name: "Start traffic" });
  await start.click();
  await expect(
    page.getByRole("button", { name: "database healthy" }),
  ).toBeVisible();
  await page.route("**/telemetry/catalog?**", (route) =>
    route.fulfill({ status: 401, json: {} }),
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Your session ended");
  await expect(
    page.getByRole("link", { name: "Open account access" }),
  ).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "Operational views" }),
  ).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Notifications" })).toHaveCount(
    0,
  );
});
