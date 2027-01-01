import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Detection } from "../src/features/telemetry/Detection";
import { account } from "../src/services/identity";

vi.mock("../src/services/identity", () => ({ account: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});
function mount(run?: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <Detection
          wid="fixture"
          service="database"
          run={run}
          minutes="1"
          canReview={false}
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

it("reports artifact absence and keeps the empty workspace usable", async () => {
  vi.mocked(account).mockResolvedValue({ available: false, runs: [] });
  mount();
  expect(await screen.findByText(/Detector unavailable/)).toBeTruthy();
  expect(screen.getByText(/Start traffic to collect/)).toBeTruthy();
  expect(vi.mocked(account)).toHaveBeenCalledTimes(1);
});

it.each([1, 5, 60])(
  "plots %i observations with separate paths across missing scores",
  async (count) => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    const items = Array.from({ length: count }, (_, i) => ({
      at: i * 5,
      inferred_at: i * 5,
      event_id: "point-" + i,
      status: i === 2 ? "missing" : "scored",
      score: i === 2 ? null : i % 2 ? 0.8 : 0.4,
      threshold: 0.6,
      severity: i === 2 ? null : i % 2 ? "critical" : "normal",
      evidence: [],
    }));
    vi.mocked(account).mockImplementation(async (path) =>
      path.endsWith("/model")
        ? { available: false, runs: [] }
        : { items: [...items].reverse(), groups: [], next_before: null },
    );
    mount("run");
    const chart = await screen.findByRole("img", { name: /Detection score/ });
    expect(chart.querySelectorAll("circle")).toHaveLength(
      items.filter((p) => p.severity === "normal").length,
    );
    expect(chart.querySelectorAll("rect")).toHaveLength(
      items.filter((p) => p.severity === "critical").length,
    );
    expect(
      chart.querySelector("path")?.getAttribute("d")?.match(/M/g),
    ).toHaveLength(count === 1 ? 1 : 2);
  },
);

it("distinguishes pending evidence from a disconnected timeline", async () => {
  let fail: () => void = () => {};
  vi.mocked(account).mockImplementation(async (path) => {
    if (path.endsWith("/model")) return { available: false, runs: [] };
    return new Promise((_, reject) => {
      fail = () => reject(new Error("offline"));
    });
  });
  mount("run");
  expect(screen.getByText(/Loading detection evidence/)).toBeTruthy();
  fail();
  expect(
    await screen.findByText(/Detection evidence unavailable/),
  ).toBeTruthy();
  expect(screen.queryByText(/No grouped alerts/)).toBeNull();
});
