import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomUUID, createHash } from "node:crypto";

// Synthetic sessions and request bodies stay out of trace archives.
test.use({ trace: "off" });
const origin = "https://identity.invalid/auth/v1";
test("new-tab signup callback refreshes through the SDK and ends on a terminal refresh failure", async ({
  page: originTab,
  context,
}) => {
  const page = await context.newPage();
  const session = fixture(2);
  let challenge = "",
    refreshed = 0;
  await context.route(origin + "/**", async (route) => {
    const url = new URL(route.request().url());
    const body = route.request().postDataJSON();
    if (url.pathname.endsWith("/signup")) {
      expect(
        url.searchParams.get("redirect_to") ===
          "http://127.0.0.1:5181/auth/callback" &&
          body.code_challenge_method === "s256",
      ).toBe(true);
      challenge = body.code_challenge;
      return route.fulfill({ json: session.user });
    }
    if (
      url.searchParams.get("grant_type") === "pkce" &&
      challenge &&
      createHash("sha256").update(body.code_verifier).digest("base64url") ===
        challenge
    ) {
      return route.fulfill({
        json: {
          ...session,
          expires_in: 10,
          expires_at: Math.floor(Date.now() / 1000) + 10,
        },
      });
    }
    if (url.searchParams.get("grant_type") === "refresh_token") {
      refreshed++;
      if (refreshed === 1)
        return route.fulfill({
          json: {
            ...session,
            expires_in: 120,
            expires_at: Math.floor(Date.now() / 1000) + 120,
          },
        });
      return route.fulfill({
        status: 400,
        json: { error_code: "refresh_token_not_found", msg: "Session ended" },
      });
    }
    return route.fulfill({
      status: 400,
      json: { msg: "Unexpected fixture request" },
    });
  });
  const pass = randomUUID();
  await originTab.goto("/auth/signup");
  await originTab.getByLabel("Full name").fill("Local operator");
  await originTab.getByLabel("Email address").fill("operator@example.invalid");
  await originTab.getByLabel("New password", { exact: true }).fill(pass);
  await originTab
    .getByLabel("Confirm new password", { exact: true })
    .fill(pass);
  await originTab.getByRole("button", { name: "Create account" }).click();
  await expect(originTab).toHaveURL(/\/auth\/verify$/);
  await page.clock.install();
  await page.goto("/auth/callback?code=signup-fixture");
  await expect(page).toHaveURL(/\/auth\/onboarding$/);
  await expect(
    page.getByText("Email confirmed.", { exact: true }),
  ).toBeVisible();
  await expect.poll(() => refreshed).toBe(1);
  await page.clock.fastForward(125000);
  await expect(page).toHaveURL(/\/auth\/expired$/);
});
function fixture(index: number) {
  const folder = process.env.SENTINEL_BROWSER_FIXTURE;
  if (!folder || !/^sentinel-browser-[\w-]+$/.test(folder))
    throw new Error("Missing disposable fixture");
  return JSON.parse(
    readFileSync(join(tmpdir(), folder, "provider.json"), "utf8"),
  )[index];
}
async function login(page: Page) {
  await page.getByLabel("Email address").fill("operator@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test("public account pages, keyboard, themes, real guest admission and revocation", async ({
  page,
}, info) => {
  // The regular installation starts with empty provider settings.
  await page.route("**/api/v1/auth/config", (r) =>
    r.fulfill({ json: { issuer: null, publishable_key: null } }),
  );
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto("/auth/login");
  await expect(page.getByText("Private access needs setup")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: info.outputPath("auth-login-dark.png"),
    fullPage: true,
  });
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Email address")).toBeFocused();
  await page.getByRole("button", { name: "Use light theme" }).click();
  await page.getByRole("link", { name: "Create an account" }).click();
  for (const width of [320, 390, 768, 1280, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    if (width === 390)
      await page.screenshot({
        path: info.outputPath("auth-signup-light.png"),
        fullPage: true,
      });
  }
  await page.getByRole("link", { name: "Back to sign in" }).click();
  await page.getByRole("button", { name: "Enter demo workspace" }).click();
  await expect(
    page.getByRole("heading", { name: "Demo workspace" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
  await page.goto("/auth/profile");
  await expect(
    page.getByRole("heading", { name: "Session expired" }),
  ).toBeVisible();
  await page.goto("/auth/callback?code=unused");
  await expect(page).toHaveURL(/\/auth\/error$/);
  await page.goto("/auth/reset-password");
  await expect(
    page.getByRole("link", { name: "Request a recovery link" }),
  ).toBeVisible();
});

test("SDK login with test transport, onboarding, profile, role, password change and logout", async ({
  page,
}, info) => {
  const session = fixture(0);
  const current = randomUUID();
  let attempts = 0,
    changed = false,
    revoked = false;
  await page.route(origin + "/**", async (r) => {
    const url = new URL(r.request().url());
    if (url.pathname.endsWith("/token")) {
      attempts++;
      return attempts === 1
        ? r.fulfill({
            status: 400,
            json: {
              error_code: "invalid_credentials",
              msg: "Invalid login credentials",
            },
          })
        : r.fulfill({ json: session });
    }
    if (url.pathname.endsWith("/user") && r.request().method() === "PUT") {
      if (r.request().postDataJSON().current_password !== current)
        return r.fulfill({
          status: 400,
          json: { error_code: "current_password_mismatch", msg: "Denied" },
        });
      changed = true;
      return r.fulfill({ json: session.user });
    }
    if (url.pathname.endsWith("/logout")) {
      revoked = true;
      return r.fulfill({ status: 204 });
    }
    return r.fulfill({
      status: 400,
      json: { msg: "Unexpected fixture request" },
    });
  });
  await page.goto("/auth/login?next=//example.invalid");
  await login(page);
  await expect(page.getByRole("alert")).toContainText("Sign-in failed");
  await page.route(
    "**/api/v1/auth/session",
    (route) =>
      route.fulfill({
        status: 503,
        contentType: "application/problem+json",
        body: JSON.stringify({ status: 503 }),
      }),
    { times: 1 },
  );
  await login(page);
  await expect(page.getByRole("alert")).toContainText(
    "local API could not open your workspace session (HTTP 503)",
  );
  await expect(page).toHaveURL(/\/auth\/login/);
  await login(page);
  await expect(page).toHaveURL(/\/auth\/onboarding$/);
  await page.getByLabel("Workspace name").fill("Platform operations");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(
    page.getByRole("heading", { name: "Platform operations" }),
  ).toBeVisible();
  await page.getByText("Rename workspace", { exact: true }).click();
  await page.getByLabel("New workspace name").fill("Operations team");
  await page.getByRole("button", { name: "Save workspace name" }).click();
  await expect(
    page.getByRole("heading", { name: "Operations team" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "profile", exact: true }).click();
  await page.getByLabel("Display name").fill("Operations lead");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();
  await page.screenshot({ path: info.outputPath("auth-profile.png") });
  expect(
    await page.evaluate(
      (tokens) => {
        const storage =
          JSON.stringify(localStorage) + JSON.stringify(sessionStorage);
        return tokens.some((token) => storage.includes(token));
      },
      [session.access_token, session.refresh_token] as string[],
    ),
  ).toBe(false);
  // A normal authenticated session still requires the current password.
  await page.evaluate(() => {
    history.pushState(history.state, "", "/auth/reset-password");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(
    page.getByRole("link", { name: "Request a recovery link" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Save new password" }),
  ).toHaveCount(0);
  await page.goBack();
  await page.getByRole("link", { name: "security", exact: true }).click();
  const pass = randomUUID();
  await page.getByLabel("Current password", { exact: true }).fill(randomUUID());
  await page.getByLabel("New password", { exact: true }).fill(pass);
  await page.getByLabel("Confirm new password", { exact: true }).fill(pass);
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Check your current password",
  );
  expect(changed).toBe(false);
  await page.getByLabel("Current password", { exact: true }).fill(current);
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
  expect(changed && revoked).toBe(true);
  expect(
    (
      await page.request.get("/api/v1/me", {
        headers: { Authorization: "Bearer " + session.access_token },
      })
    ).status(),
  ).toBe(401);
});

for (const newTab of [false, true]) {
  test(
    "SDK signup, duplicate response and recovery exchange in " +
      (newTab ? "a new tab" : "the original tab"),
    async ({ page: originTab, context }) => {
      const session = fixture(newTab ? 3 : 1);
      let page = originTab;
      let signups = 0,
        challenge = "",
        used = false,
        reset = false;
      await context.route(origin + "/**", async (r) => {
        const url = new URL(r.request().url());
        if (url.pathname.endsWith("/signup")) {
          signups++;
          return signups === 1
            ? r.fulfill({ json: session.user })
            : r.fulfill({
                status: 422,
                json: { code: "user_already_exists", msg: "Duplicate" },
              });
        }
        if (url.pathname.endsWith("/recover")) {
          expect(
            url.searchParams.get("redirect_to") ===
              "http://127.0.0.1:5181/auth/callback" &&
              r.request().postDataJSON().code_challenge_method === "s256",
          ).toBe(true);
          challenge = r.request().postDataJSON().code_challenge;
          used = false;
          return r.fulfill({ json: {} });
        }
        if (
          url.pathname.endsWith("/token") &&
          url.searchParams.get("grant_type") === "pkce"
        ) {
          const verifier = r.request().postDataJSON().code_verifier;
          if (
            !used &&
            typeof verifier === "string" &&
            challenge &&
            createHash("sha256").update(verifier).digest("base64url") ===
              challenge
          ) {
            used = true;
            return r.fulfill({ json: session });
          }
        }
        if (url.pathname.endsWith("/user")) {
          reset =
            used &&
            r.request().method() === "PUT" &&
            r.request().headers().authorization ===
              "Bearer " + session.access_token &&
            !Object.hasOwn(r.request().postDataJSON(), "current_password");
          if (!reset)
            return r.fulfill({ status: 403, json: { msg: "Denied" } });
          return r.fulfill({ json: session.user });
        }
        if (url.pathname.endsWith("/logout")) return r.fulfill({ status: 204 });
        return r.fulfill({ status: 400, json: { msg: "Invalid transaction" } });
      });
      const pass = randomUUID();
      for (let index = 0; index < 2; index++) {
        await page.goto("/auth/signup");
        await page.getByLabel("Full name").fill("Local operator");
        await page.getByLabel("Email address").fill("operator@example.invalid");
        await page.getByLabel("New password", { exact: true }).fill(pass);
        await page
          .getByLabel("Confirm new password", { exact: true })
          .fill(pass);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(
          page.getByRole("heading", { name: "Check your email" }),
        ).toBeVisible();
      }
      await page.goto("/auth/forgot-password");
      await page.getByLabel("Email address").fill("operator@example.invalid");
      await page.getByRole("button", { name: "Send recovery link" }).click();
      await expect(
        page.getByRole("heading", { name: "Check your email" }),
      ).toBeVisible();
      if (newTab) {
        page = await context.newPage();
        await originTab.close();
      } else {
        await page.reload();
      }
      await page.goto("/auth/callback?code=fixture-once");
      await expect(page).toHaveURL(/\/auth\/reset-password$/);
      if (!newTab) {
        await page.reload();
        await expect(
          page.getByRole("link", { name: "Request a recovery link" }),
        ).toBeVisible();
        await expect(
          page.getByRole("button", { name: "Save new password" }),
        ).toHaveCount(0);
        await page
          .getByRole("link", { name: "Request a recovery link" })
          .click();
        await page.getByLabel("Email address").fill("operator@example.invalid");
        await page.getByRole("button", { name: "Send recovery link" }).click();
        await expect(page).toHaveURL(/\/auth\/verify$/);
        await page.goto("/auth/callback?code=fresh-fixture");
        await expect(page).toHaveURL(/\/auth\/reset-password$/);
      }
      await page.getByLabel("New password", { exact: true }).fill(pass);
      await page.getByLabel("Confirm new password", { exact: true }).fill(pass);
      await page.getByRole("button", { name: "Save new password" }).click();
      await expect(page).toHaveURL(/\/auth\/signed-out$/);
      await expect(
        page.getByText("Password updated. Sign in with your new password."),
      ).toBeVisible();
      expect(reset && used).toBe(true);
      await page.goto("/auth/callback?code=fixture-once");
      await expect(page).toHaveURL(/\/auth\/error$/);
      await expect(page.getByText(/No pending request/)).toBeVisible();
    },
  );
}

test("invalid, expired, consumed and profile-mismatched links cannot authorize a reset", async ({
  page,
  context,
  browser,
}) => {
  let exchanges = 0,
    updates = 0;
  let rejection = "flow_state_expired";
  await context.route(origin + "/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/recover")) return route.fulfill({ json: {} });
    if (url.searchParams.get("grant_type") === "pkce") exchanges++;
    if (route.request().method() === "PUT") updates++;
    return route.fulfill({
      status: 400,
      headers: {
        "X-Supabase-Api-Version": "2024-01-01",
        "Access-Control-Expose-Headers": "X-Supabase-Api-Version",
      },
      json: { code: rejection, msg: "Request rejected" },
    });
  });
  for (const suffix of [
    "",
    "?code=",
    "?code=a&code=b",
    "?code=%20",
    "?type=recovery",
    "?code=a#access_token=x",
    "#error_code=otp_expired",
  ]) {
    await page.goto("/auth/callback" + suffix);
    await expect(page).toHaveURL(/\/auth\/error$/);
    await expect(page.getByRole("status")).toContainText(
      suffix.includes("otp_expired")
        ? "expired or has already been used"
        : "incomplete or invalid",
    );
  }
  for (rejection of ["flow_state_expired", "flow_state_not_found"]) {
    await page.goto("/auth/forgot-password");
    await page.getByLabel("Email address").fill("operator@example.invalid");
    await page.getByRole("button", { name: "Send recovery link" }).click();
    await expect(page).toHaveURL(/\/auth\/verify$/);
    if (!exchanges) {
      const other = await browser.newContext({
        baseURL: "http://127.0.0.1:5181",
      });
      try {
        let calls = 0;
        await other.route(origin + "/**", (r) => {
          calls++;
          return r.abort();
        });
        const tab = await other.newPage();
        await tab.goto("/auth/callback?code=isolated");
        await expect(tab.getByText(/No pending request/)).toBeVisible();
        expect(calls).toBe(0);
      } finally {
        await other.close();
      }
    }
    await page.goto("/auth/callback?code=isolated");
    await expect(page.getByRole("status")).toContainText(
      "expired or has already been used",
    );
  }
  await page.goto("/auth/reset-password");
  await page.reload();
  await expect(
    page.getByRole("link", { name: "Request a recovery link" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Save new password" }),
  ).toHaveCount(0);
  expect({ exchanges, updates }).toEqual({ exchanges: 2, updates: 0 });
});
