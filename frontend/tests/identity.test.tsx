import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { StrictMode, useEffect } from "react";
import {
  Field,
  Form,
  passwordUpdateIssue,
} from "../src/features/identity/forms";
import {
  passwordIssue,
  returnPath,
  sessionStorageAdapter,
} from "../src/services/identity";
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.useRealTimers();
});
it("shares only the pending verifier within one issuer and expires it", () => {
  vi.useFakeTimers();
  const a = sessionStorageAdapter("one", "issuer");
  a.setItem("one", "session fixture");
  a.setItem("one-code-verifier", "verifier fixture");
  const b = sessionStorageAdapter("two", "issuer");
  expect(b.getItem("two")).toBeNull();
  expect(b.getItem("two-code-verifier")).toEqual("verifier fixture");
  expect(
    sessionStorageAdapter("two", "other").getItem("two-code-verifier"),
  ).toBeNull();
  expect(
    JSON.stringify(localStorage) + JSON.stringify(sessionStorage),
  ).not.toContain("session fixture");
  vi.advanceTimersByTime(900001);
  expect(b.getItem("two-code-verifier")).toBeNull();
  expect(sessionStorage.length).toBe(0);
  expect(localStorage.length).toBe(0);
});
it("keeps a newer request when an older exchange finishes", () => {
  const a = sessionStorageAdapter("a", "issuer");
  const b = sessionStorageAdapter("b", "issuer");
  a.setItem("a-code-verifier", "first");
  expect(a.getItem("a-code-verifier")).toBe("first");
  b.setItem("b-code-verifier", "second");
  a.removeItem("a-code-verifier");
  expect(b.getItem("b-code-verifier")).toBe("second");
  b.removeItem("b-code-verifier");
  expect(localStorage.length).toBe(0);
});
it("limits redirects to known internal account pages", () => {
  for (const path of [
    "//example.invalid",
    "https://example.invalid",
    "/auth/profile?next=x",
    "/auth/callback",
    null,
  ])
    expect(returnPath(path)).toBe("/auth/workspace");
  expect(returnPath("/auth/profile")).toBe("/auth/profile");
});
it("scrubs callback material before rendering and exchanges once across Strict Mode effect replay", async () => {
  history.replaceState(null, "", "/auth/callback?code=isolated");
  vi.resetModules();
  const { completeCallback } = await import("../src/services/callback");
  expect(location.pathname + location.search + location.hash).toBe(
    "/auth/callback",
  );
  const exchange = vi.fn(async () => "/auth/reset-password");
  const navigate = vi.fn();
  function Callback() {
    useEffect(() => {
      let active = true;
      void completeCallback(exchange).then((path) => {
        if (active) navigate(path);
      });
      return () => {
        active = false;
      };
    }, []);
    return null;
  }
  render(
    <StrictMode>
      <Callback />
    </StrictMode>,
  );
  await waitFor(() => expect(navigate).toHaveBeenCalledTimes(1));
  expect(exchange).toHaveBeenCalledTimes(1);
  await expect(completeCallback(exchange)).rejects.toMatchObject({
    reason: "invalid",
  });
  expect(exchange).toHaveBeenCalledTimes(1);
  history.replaceState(null, "", "/");
});
it("validates password length, byte limit and confirmation", () => {
  expect(passwordIssue("a".repeat(12), "a".repeat(12))).toBe("");
  expect(passwordIssue("short", "short")).toBeTruthy();
  expect(passwordIssue("🙂".repeat(19), "🙂".repeat(19))).toBeTruthy();
  expect(passwordIssue("a".repeat(12), "different")).toMatch(/match/);
});
it("toggles password visibility without submitting or changing its value", () => {
  const run = vi.fn();
  render(
    <Form label="Sign in" run={run}>
      <Field
        name="password"
        label="Password"
        type="password"
        auto="current-password"
      />
    </Form>,
  );
  const input = screen.getByLabelText("Password") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "sample" } });
  fireEvent.click(screen.getByRole("button", { name: "Show password" }));
  expect(input.type).toBe("text");
  expect(input.value).toBe("sample");
  expect(run).not.toHaveBeenCalled();
});
it("identifies password reuse only by the documented provider code", () => {
  expect(passwordUpdateIssue("same_password", "Try again").message).toBe(
    "Your new password must differ from your current password.",
  );
  for (const code of [undefined, "unknown", "current_password_mismatch"])
    expect(passwordUpdateIssue(code, "Try again").message).toBe("Try again");
});
