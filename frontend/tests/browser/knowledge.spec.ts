import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomUUID } from "node:crypto";

test.use({ trace: "off" });
test("version and archive a private runbook and resolve the original citation", async ({
  page,
}) => {
  if (process.env.SENTINEL_TEST_LOCAL_OLLAMA === "1") test.setTimeout(90000);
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
  await page.getByLabel("Workspace name").fill("Knowledge review");
  await button("Create workspace").click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  await button("Runbooks").click();
  await button("Create runbook").click();
  await page.getByLabel("Runbook title").fill("Quartz checkout observations");
  await page.getByLabel("Applicable service").selectOption("checkout");
  await page.getByLabel("Service owner").fill("Checkout operators");
  const original = "Compare quartz observations with the checkout baseline.";
  await page
    .getByLabel("Procedure text")
    .fill("# Diagnostic steps\n" + original);
  await button("Save revision").click();
  await expect(page.getByLabel("Document version")).toHaveValue("1");
  await button("Incidents").click();
  await page.getByText("Create incident", { exact: true }).click();
  await page
    .getByLabel("Title", { exact: true })
    .fill("Quartz checkout observations");
  await page
    .getByLabel("Description", { exact: true })
    .fill("Review quartz checkout measurements");
  await page.getByLabel("Affected service").selectOption("checkout");
  await button("Save incident").click();
  await page.getByText("AI investigator", { exact: true }).click();
  await page.getByLabel("Generation mode").selectOption("local_llm");
  await button("Start investigation").click();
  await button("Generate report").click();
  if (process.env.SENTINEL_TEST_LOCAL_OLLAMA === "1") {
    await expect(
      page.getByText(
        /Local model-assisted briefing · Local model selected cited findings/,
      ),
    ).toBeVisible({ timeout: 55000 });
    await page.getByText("Generation provenance", { exact: true }).click();
    await expect(page.getByText(/qwen2\.5:1\.5b/)).toBeVisible();
    await expect(page.getByText("Prompt · schema-selection-v1")).toBeVisible();
  } else {
    await expect(
      page.getByText(
        /Deterministic evidence report · Local inference disabled/,
      ),
    ).toBeVisible();
  }
  await expect(
    page.getByText(/No correlated snapshot is attached/),
  ).toBeVisible();
  await button("Runbooks").click();
  await page
    .getByRole("button", { name: /Quartz checkout observations.*v1/ })
    .click();
  await button("Edit runbook").click();
  await page
    .getByLabel("Procedure text")
    .fill("# Diagnostic steps\nReview the revised quartz observations.");
  await button("Save revision").click();
  await expect(page.getByLabel("Document version")).toHaveValue("2");
  await button("Archive version").click();
  await expect(page.getByLabel("Document version")).toHaveValue("3");
  await page.getByLabel("Document version").selectOption("1");
  await expect(page.getByText(original, { exact: true })).toBeVisible();
  await button("Incidents").click();
  await page.getByText("AI investigator", { exact: true }).click();
  await page.getByLabel("Investigation history").selectOption({ index: 1 });
  await page
    .getByRole("heading", { name: "Runbook guidance", exact: true })
    .locator("..")
    .getByRole("button", {
      name: /Inspect source for Quartz checkout observations/,
    })
    .click();
  await expect(
    page.getByRole("complementary", { name: "Cited evidence" }),
  ).toContainText(original);
});
test("retrieve an original runbook and review a cited incident investigation", async ({
  page,
}, info) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/auth/login");
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  await page.getByRole("link", { name: "Open operational overview" }).click();
  const nav = page.getByRole("navigation", { name: "Operational views" });
  await nav.getByRole("button", { name: "Runbooks" }).focus();
  await page.keyboard.press("Enter");
  await page.getByLabel("Search passages").fill("connection acquisition pool");
  await page.getByRole("button", { name: "Search library" }).click();
  await expect(
    page.getByRole("heading", { name: "Matching passages" }),
  ).toBeVisible();
  await page
    .getByRole("button", {
      name: /Database connection pool exhaustion · Observable/,
    })
    .first()
    .click();
  const inspector = page.getByRole("region", { name: "Document inspector" });
  await expect(
    inspector.getByRole("heading", { name: "Diagnostic steps", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Create runbook" }),
  ).toHaveCount(0);
  await inspector.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("m7-library.png") });
  await nav.getByRole("button", { name: "Monitoring" }).click();
  await page.getByRole("button", { name: "Start traffic" }).click();
  await page.getByRole("button", { name: "database healthy" }).waitFor();
  await page.getByRole("button", { name: "Activate fault" }).click();
  await page.getByRole("button", { name: "database degraded" }).waitFor();
  await nav.getByRole("button", { name: "Incidents", exact: true }).click();
  await page
    .getByRole("button", { name: "database degradation", exact: true })
    .click();
  await page.getByText("AI investigator", { exact: true }).click();
  await expect(page.getByText("No investigations recorded.")).toBeVisible();
  const reads: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/investigations"))
      reads.push(request.url());
  });
  await page.getByRole("button", { name: "Start investigation" }).click();
  await page.getByRole("button", { name: "Cancel investigation" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Investigation cancelled" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Start investigation" }).click();
  await page.getByRole("button", { name: "Generate report" }).click();
  await expect(
    page.getByRole("heading", { name: "Incident briefing" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Ranked hypotheses" }),
  ).toBeVisible();
  await page.evaluate(() =>
    window.dispatchEvent(new Event("visibilitychange")),
  );
  expect(reads).toHaveLength(0);
  const investigation = page.getByRole("region", { name: "AI investigation" });
  const refresh = investigation.getByRole("button", {
    name: "Refresh history",
  });
  await page.route(
    "**/investigations",
    (route) =>
      route.fulfill({
        status: 429,
        headers: { "X-Incident-Reason": "query_capacity" },
        body: "",
      }),
    { times: 1 },
  );
  await refresh.click();
  await expect(investigation.getByRole("alert")).toContainText(
    "Both evidence query slots are busy",
  );
  await expect(
    investigation.getByRole("heading", { name: "Incident briefing" }),
  ).toBeVisible();
  await investigation.getByRole("button", { name: "Retry history" }).click();
  await expect(investigation.getByRole("alert")).toHaveCount(0);
  await expect(
    page.getByLabel("Investigation history").locator("option"),
  ).toHaveCount(3);
  const dark = page.getByRole("button", { name: "Use dark theme" });
  if (await dark.count()) await dark.click();
  await page
    .getByRole("button", { name: /Inspect source for 1\. database/ })
    .first()
    .click();
  const source = page.getByRole("complementary", { name: "Cited evidence" });
  await expect(source).toBeFocused();
  await expect(source).toContainText("dependency-evidence-v1");
  const recoveryLink = page.getByRole("button", {
    name: /Inspect source for Recovery was/,
  });
  await recoveryLink.click();
  const raw = source.locator("pre");
  await expect(raw).toBeHidden();
  await source.getByText("Raw source JSON", { exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(raw).toBeVisible();
  await expect(raw).toContainText("recovery_samples");
  await expect(
    source.locator("dd").filter({ hasText: "UTC" }).first(),
  ).toBeVisible();
  expect(
    await raw.evaluate(
      (el) => el.clientHeight <= 288 && el.scrollHeight > el.clientHeight,
    ),
  ).toBe(true);
  await source.getByRole("button", { name: "Close source" }).click();
  await expect(recoveryLink).toBeFocused();
  await page
    .getByRole("button", { name: /Inspect source for 1\. database/ })
    .first()
    .click();
  await expect(raw).toBeHidden();
  await page
    .getByRole("heading", { name: "Incident briefing" })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("m7-briefing.png") });
  await page.setViewportSize({ width: 375, height: 810 });
  const light = page.getByRole("button", { name: "Use light theme" });
  if (await light.count()) await light.click();
  await page
    .getByRole("button", { name: /Inspect source for Review the cited/ })
    .click();
  await expect(source).toContainText("Compare pool occupancy");
  await expect(source).toBeFocused();
  expect(
    (
      await source
        .locator("dd")
        .filter({
          hasText: /Compare pool occupancy with database query latency/,
        })
        .boundingBox()
    )?.width,
  ).toBeGreaterThan(180);
  await source.scrollIntoViewIfNeeded();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({ path: info.outputPath("m7-mobile-source.png") });
  await page.getByLabel("Investigation history").selectOption("");
  const completed = page
    .getByLabel("Investigation history")
    .locator("option")
    .filter({ hasText: "complete" });
  await page
    .getByLabel("Investigation history")
    .selectOption((await completed.getAttribute("value")) ?? "");
  await expect(
    page.getByRole("heading", { name: "Incident briefing" }),
  ).toBeVisible();
  expect(errors).toEqual([]);
});
