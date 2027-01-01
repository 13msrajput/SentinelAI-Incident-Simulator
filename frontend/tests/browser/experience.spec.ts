import { expect, test } from "@playwright/test";
test.use({ trace: "off" });
test("search the current workspace, return through history and read incident notifications", async ({
  page,
}) => {
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/auth/login");
  await button("Enter demo workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Start traffic").click();
  await button("Activate fault").click();
  await button("database degraded").waitFor();
  await button("Pause").click();
  await button("Search workspace").focus();
  await page.keyboard.press("Control+k");
  const search = page.getByRole("combobox", { name: /Search pages/ });
  await expect(search).toBeFocused();
  await search.fill("pool exhaustion");
  await expect(
    page.getByRole("option", { name: /Database connection pool/ }).first(),
  ).toBeVisible();
  await search.fill("database degradation");
  await page
    .getByRole("option", { name: /database degradation/ })
    .first()
    .click();
  await expect(button("AI investigator")).toBeVisible();
  await button("Remediation").click();
  await expect(
    page.getByRole("region", { name: "Remediation review" }),
  ).toBeVisible();
  await page.goBack();
  await expect(button("Response")).toHaveAttribute("aria-pressed", "true");
  await page.goForward();
  await expect(button("Remediation")).toHaveAttribute("aria-pressed", "true");
  await button("Notifications").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/Unread · New incident/).first()).toBeVisible();
  await dialog.getByLabel("Severity").selectOption("critical");
  await button("Mark visible read").click();
  await expect(dialog.getByText(/Unread · New incident/)).toHaveCount(0);
  await button("Notification preferences").click();
  await dialog.getByLabel("New incident").uncheck();
  await page.keyboard.press("Escape");
  await expect(button("Notifications")).toBeFocused();
  await button("Notifications").click();
  await expect(dialog.getByText("No matching notifications.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 320, height: 740 });
  await button("Search workspace").click();
  await search.fill("gateway");
  await page
    .getByRole("option", { name: "gateway Service", exact: true })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Service", exact: true }),
  ).toHaveValue("gateway");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
