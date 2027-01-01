import { expect, test, type Page, type Locator } from "@playwright/test";

test.use({ trace: "off" });

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

async function activate(page: Page, trigger: Locator) {
  await expect(trigger).toBeEnabled();
  await trigger.focus();
  await page.keyboard.press("Enter");
}

async function checkLoop(page: Page, label: string) {
  const modal = page.locator("dialog:modal");
  await expect(modal).toHaveCount(1);
  expect(
    await modal.evaluate((el) => el.contains(document.activeElement)),
    label + " initial",
  ).toBe(true);
  for (const key of ["Shift+Tab", "Tab"]) {
    for (let i = 0; i < 10; i++) {
      await page.keyboard.press(key);
      const inside = await modal.evaluate((el) =>
        el.contains(document.activeElement),
      );
      expect(inside, label + " " + key + " " + i).toBe(true);
    }
  }
}

async function demo(page: Page) {
  await page.goto("/auth/login");
  await button(page, "Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await expect(button(page, "Start traffic")).toBeEnabled();
}

async function requestApproval(page: Page) {
  await demo(page);
  await button(page, "Start traffic").click();
  await button(page, "database healthy").waitFor();
  await button(page, "Activate fault").click();
  await button(page, "database degraded").waitFor();
  await button(page, "Incidents").click();
  await button(page, "database degradation").click();
  await button(page, "Remediation").click();
  await button(page, "Request approval").click();
  const approve = button(page, "Approve");
  const dialog = page.locator("dialog:modal");
  await expect(approve).toBeEnabled();
  await expect(dialog).toHaveCount(0);
  const writes: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().includes("/remediations/"))
      writes.push(r.postDataJSON().operation);
  });
  return { approve, dialog, writes };
}

test("an expired review keeps the reason and cannot approve", async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.clock.install();
  const { approve, dialog, writes } = await requestApproval(page);
  await activate(page, approve);
  const field = dialog.getByLabel("Decision reason");
  await field.fill("Keep this draft");
  await page.keyboard.press("Shift+Tab");
  const confirm = button(page, "Confirm approval");
  await expect(confirm).toBeFocused();
  await page.clock.fastForward(91000);
  await expect(confirm).toBeDisabled();
  await expect(field).toBeFocused();
  await expect(field).toHaveValue("Keep this draft");
  await page.keyboard.press("Shift+Tab");
  await expect(button(page, "Go back")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(field).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: /Recovery review/ }),
  ).toBeFocused();
  expect(writes).toEqual([]);
});

test("approval, closed review and expiry are distinct keyboard contexts", async ({
  page,
}) => {
  test.setTimeout(110000);
  const realTime = process.env.SENTINEL_REAL_EXPIRY === "1";
  if (!realTime) await page.clock.install();
  const { approve, dialog, writes } = await requestApproval(page);
  const theme = page.getByRole("button", { name: /Use (light|dark) theme/ });
  const original = await theme.getAttribute("aria-label");
  await activate(page, approve);
  await expect(dialog.getByLabel("Decision reason")).toBeFocused();
  await checkLoop(page, "approval");
  const background = page.locator("header button[aria-label*='theme']");
  await background.scrollIntoViewIfNeeded();
  await expect(background).toBeInViewport();
  const bounds = (await background.boundingBox())!;
  const point = {
    x: bounds.x + bounds.width / 2,
    y: bounds.y + bounds.height / 2,
  };
  expect(
    await dialog.evaluate(
      (el, { x, y }) => document.elementFromPoint(x, y) === el,
      point,
    ),
  ).toBe(true);
  await page.mouse.click(point.x, point.y);
  await expect(background).toHaveAttribute("aria-label", original!);
  await expect(dialog.getByLabel("Decision reason")).toBeFocused();
  await background.focus();
  await expect(background).not.toBeFocused();
  await expect(dialog).toHaveCount(1);
  await checkLoop(page, "approval after backdrop click");
  await page.keyboard.press("Escape");
  await expect(approve).toBeFocused();
  await activate(page, approve);
  await page.keyboard.press("Tab");
  await expect(button(page, "Go back")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(approve).toBeFocused();
  expect(writes).toEqual([]);
  await activate(page, approve);
  await dialog
    .getByLabel("Decision reason")
    .fill("Check the synthetic observations");
  await activate(page, button(page, "Confirm approval"));
  const release = button(page, "Release to executor");
  await expect(release).toBeEnabled();
  await expect(dialog).toHaveCount(0);
  const heading = page.getByRole("heading", { name: /Recovery review/ });
  await expect(heading).toBeFocused();
  // The theme is accessible only in the non-modal review.
  for (let i = 0; i < 60; i++) {
    await page.keyboard.press("Shift+Tab");
    if (await theme.evaluate((el) => el === document.activeElement)) break;
  }
  await expect(theme).toBeFocused();
  await activate(page, release);
  const field = dialog.getByLabel("Decision reason");
  await expect(field).toBeFocused();
  await field.fill("Preserve this unsent reason");
  await page.keyboard.press("Shift+Tab");
  const confirm = button(page, "Confirm release");
  await expect(confirm).toBeFocused();
  if (!realTime) await page.clock.fastForward(46000);
  await expect(confirm).toBeDisabled({ timeout: 50000 });
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(field).toBeFocused();
  await expect(field).toHaveValue("Preserve this unsent reason");
  await checkLoop(page, "expired release");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(heading).toBeFocused();
  await expect(button(page, "Record expiry")).toBeEnabled();
  expect(writes).toEqual(["approve"]);
});

test("search, navigation, probe and workspace dialogs keep and restore keyboard focus", async ({
  page,
}) => {
  test.setTimeout(65000);
  async function check(trigger: Locator, label: string) {
    await activate(page, trigger);
    await checkLoop(page, label);
    await page.keyboard.press("Escape");
    await expect(page.locator("dialog:modal")).toHaveCount(0);
    await expect(trigger).toBeFocused();
  }
  await page.goto("/");
  await check(button(page, "Search pages"), "pages");
  await page.setViewportSize({ width: 390, height: 844 });
  await check(button(page, "Open navigation"), "navigation");
  await check(
    page.getByRole("button", { name: /Database readiness/ }),
    "probe",
  );
  await page.setViewportSize({ width: 1366, height: 768 });
  await demo(page);
  for (const name of [
    "Search workspace",
    "Notifications",
    "Console settings",
  ]) {
    await check(button(page, name), name);
  }
  await activate(page, button(page, "Notifications"));
  await activate(page, button(page, "Notification preferences"));
  await expect(button(page, "Close dialog")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(button(page, "Notifications")).toBeFocused();
});
