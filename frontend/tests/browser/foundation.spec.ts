import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

test("laptop probes, inspection, keyboard search and theme persistence", async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "All checks passed" }),
  ).toBeVisible();
  await page.getByRole("button", { name: /Database readiness/ }).click();
  await expect(page).toHaveURL(/probe=ready/);
  const detail = page.getByRole("complementary", {
    name: "Selected probe details",
  });
  await expect(detail.getByText("200")).toBeVisible();
  await expect(detail.locator(".request code")).toHaveText(/^[a-f0-9-]{36}$/);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: info.outputPath("laptop-dark.png") });
  await page.getByRole("button", { name: "Use light theme" }).click();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Use dark theme" }),
  ).toBeVisible();
  const trigger = page.getByRole("button", { name: "Search pages" });
  await trigger.focus();
  await page.keyboard.press("Control+k");
  const input = page.getByRole("textbox", { name: "Page name" });
  await expect(input).toBeFocused();
  await input.fill("missing");
  await expect(page.getByText("No pages found")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await page.keyboard.press("Control+k");
  await input.fill("history");
  await input.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Check history" }),
  ).toBeVisible();
  await expect(page.getByText("2/2 passed")).toBeVisible();
  await page.locator(".history-list summary").press("Enter");
  await expect(page.locator(".history-list code")).toHaveCount(2);
  await expect(page.locator(".history-list code").first()).toContainText(
    "HTTP 200",
  );
  expect(errors).toEqual([]);
});
test("mobile navigation, reduced motion and recovery after connection loss", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "All checks passed" }),
  ).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath("mobile-light.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(
    await page
      .locator(".action")
      .evaluate((el) => getComputedStyle(el).transitionDuration),
  ).toBe("0s");
  const probeButton = page.getByRole("button", { name: /Database readiness/ });
  await probeButton.click();
  await expect(page.getByRole("dialog").getByText("200")).toBeVisible();
  await page.getByRole("button", { name: "Back to checks" }).click();
  await expect(probeButton).toBeFocused();
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page
    .getByRole("dialog")
    .getByRole("link", { name: "Check history" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Check history" }),
  ).toBeVisible();
  await page.goBack();
  await page.context().setOffline(true);
  await page.getByRole("button", { name: "Run checks" }).click();
  await expect(
    page.getByRole("heading", { name: "Connection unavailable" }),
  ).toBeVisible();
  await probeButton.click();
  await expect(page.getByText(/Confirm the local API/)).toBeVisible();
  await page.keyboard.press("Escape");
  await page.context().setOffline(false);
  await page.getByRole("button", { name: "Run checks" }).click();
  await expect(
    page.getByRole("heading", { name: "All checks passed" }),
  ).toBeVisible();
});

test("pending probes, live API with unready storage, then migration recovery", async ({
  page,
}, info) => {
  const folder = process.env.SENTINEL_BROWSER_FIXTURE;
  if (!folder || !/^sentinel-browser-[\w-]+$/.test(folder)) {
    throw new Error(
      "The disposable browser database was not supplied by the test server.",
    );
  }
  const root = resolve("..");
  const database = join(tmpdir(), folder, "browser.db").replaceAll("\\", "/");
  const python = join(
    root,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
  function migrate(
    direction: "upgrade" | "downgrade",
    revision: "head" | "base",
  ) {
    execFileSync(
      python,
      ["-m", "alembic", "-c", "backend/alembic.ini", direction, revision],
      {
        cwd: root,
        env: {
          ...process.env,
          SENTINEL_PROFILE: "test",
          DATABASE_URL: "sqlite:///" + database,
        },
      },
    );
  }
  // Hold delivery of the real GETs until the pending UI has been inspected.
  let release!: () => void;
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/v1/*", async (route) => {
    await promise;
    await route.continue();
  });
  migrate("downgrade", "base");
  try {
    await page.goto("/?probe=ready");
    await expect(
      page.getByRole("heading", { name: "Checking system" }),
    ).toBeVisible();
    await expect(page.locator(".request code")).toHaveText("Pending");
    await expect(
      page.getByRole("button", { name: "Checking…" }),
    ).toBeDisabled();
    await page.screenshot({ path: info.outputPath("loading.png") });
    release();
    await expect(
      page.getByRole("heading", { name: "Attention required" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: /API liveness/ }),
    ).toContainText("Passed");
    const detail = page.getByRole("complementary", {
      name: "Selected probe details",
    });
    await expect(detail.getByText("503", { exact: true })).toBeVisible();
    await expect(detail.locator(".request code")).toHaveText(/^[a-f0-9-]{36}$/);
    await page.screenshot({ path: info.outputPath("storage-unready.png") });
  } finally {
    release();
    migrate("upgrade", "head");
  }
  await page.getByRole("button", { name: "Run checks" }).click();
  await expect(
    page.getByRole("heading", { name: "All checks passed" }),
  ).toBeVisible();
  await expect(page.getByText("200", { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("recovered.png") });
});
