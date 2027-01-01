import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { LogDetail } from "../src/features/telemetry/LogDetail";
import { reading } from "../src/features/telemetry/data";

it("renders untrusted log text literally", () => {
  const msg = "<strong>operator text</strong>";
  const { container } = render(
    <QueryClientProvider client={new QueryClient()}>
      <LogDetail
        base="/workspaces/test"
        row={{
          occurred_at: "2026-12-04T00:00:00Z",
          event_id: "fixture",
          service_id: "database",
          severity: "info",
          trace_id: null,
          span_id: null,
          correlation_id: null,
          attributes: {},
          payload: { message: msg },
        }}
      />
    </QueryClientProvider>,
  );
  expect(screen.getByText(msg).tagName).toBe("SPAN");
  expect(container.querySelector("summary span")?.childElementCount).toBe(0);
});
it("distinguishes missing denominators from measured zero errors", () => {
  const point = {
    at: 0,
    service_id: "gateway",
    measures: { request_count: 0, error_count: 0 },
  };
  expect(reading(point, "error_rate")).toBeUndefined();
  expect(
    reading(
      { ...point, measures: { request_count: 50, error_count: 0 } },
      "error_rate",
    ),
  ).toBe(0);
  expect(
    reading(
      { ...point, measures: { request_count: 50, error_count: 5 } },
      "error_rate",
    ),
  ).toBe(10);
});
