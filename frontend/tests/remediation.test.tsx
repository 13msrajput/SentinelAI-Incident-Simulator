import { render, screen, within, cleanup } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Comparison, type Sample } from "../src/features/remediation/Review";

afterEach(cleanup);
const before: Sample = {
  at: 100,
  service: "database",
  received: 101,
  latency_ms: 175.2,
  errors_pct: 16.78,
  requests_s: 9,
  cpu_pct: 23,
  memory_pct: 44,
  pool_pct: 98.2,
  health: "degraded",
  score: 0.86,
  threshold: 0.64,
  sources: {},
};
it("shows only received values with units and a keyboard region", () => {
  render(
    <Comparison
      before={before}
      after={[{ ...before, at: 105, pool_pct: 45, health: "healthy" }]}
    />,
  );
  const table = screen.getByRole("region", { name: "Service measurements" });
  expect(table.tabIndex).toBe(0);
  expect(within(table).getByText("98.20")).toBeTruthy();
  expect(within(table).getByText("45.00")).toBeTruthy();
  expect(within(table).queryByText(/After 2/)).toBeNull();
});
it("does not present a missing pool measurement as zero", () => {
  render(
    <Comparison
      before={{ ...before, service: "checkout", pool_pct: null }}
      after={[]}
    />,
  );
  expect(screen.queryByText("Pool · %")).toBeNull();
  expect(screen.queryByText("healthy")).toBeNull();
});
