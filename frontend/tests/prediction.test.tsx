import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Predictions from "../src/features/prediction/Predictions";
import { Forecast } from "../src/features/prediction/Forecast";
import type { Point } from "../src/features/prediction/data";
import { account } from "../src/services/identity";

vi.mock("../src/services/identity", () => ({ account: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <Predictions
        workspace={{ id: "one", name: "Demo", role: "demo" }}
        service="gateway"
        run={{
          id: "two",
          step: 6,
          state: "running",
          version: 7,
          started: 0,
          pattern: "burst",
          seed: 42,
          fault: null,
        }}
        panel="live"
        select={vi.fn()}
        monitor={vi.fn()}
        incidents={vi.fn()}
      />
    </QueryClientProvider>,
  );
}
it("bounds queries to the selected run and surfaces unavailable metrics", async () => {
  vi.mocked(account).mockResolvedValue({
    active: "v",
    items: [],
    status: "unavailable",
    shifts: [],
    age: null,
  });
  mount();
  expect((await screen.findByRole("alert")).textContent).toMatch(
    /Model unavailable/,
  );
  expect(vi.mocked(account).mock.calls[0]?.[0]).toBe(
    "/workspaces/one/predictions?service_id=gateway&run_id=two",
  );
  expect(screen.queryByRole("img")).toBeNull();
});
it("keeps historical predictions separate after a failed read and retry", async () => {
  vi.mocked(account)
    .mockRejectedValueOnce(new Error("internal"))
    .mockResolvedValue({
      active: "v",
      items: [],
      status: "stale",
      shifts: [],
      age: 32,
    });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText(/Stale forecast/)).toBeTruthy();
  expect(screen.queryByText("internal")).toBeNull();
});
it("ages a saved receipt locally even when another read has not completed", async () => {
  vi.mocked(account).mockResolvedValue({
    active: "v",
    items: [
      {
        at: 30,
        status: "scored",
        version: "v",
        observed: [12, 0, 3, 20, 40],
        forecasts: { 35: [12, 0, 4, 22, 42], 40: [12, 0, 5, 24, 47] },
        risks: {},
        elapsed_us: 1,
      },
    ],
    status: "scored",
    shifts: [],
    age: 29,
  });
  mount();
  expect(await screen.findByText("Failure risk")).toBeTruthy();
  const now = Date.now();
  const time = vi.spyOn(Date, "now").mockReturnValue(now + 3000);
  try {
    expect(
      await screen.findByText(/Stale forecast/, {}, { timeout: 3000 }),
    ).toBeTruthy();
    expect(screen.getByText("Historical risk")).toBeTruthy();
    expect(vi.mocked(account)).toHaveBeenCalledTimes(1);
  } finally {
    time.mockRestore();
  }
});
it("breaks lines at gaps and labels the database forecast in percent", () => {
  const items: Point[] = [15, 10, 5, 0].map((at) => ({
    at,
    observed: at === 10 ? null : [15, 0, 5, 25, 35, 50],
    version: "v",
    status: "scored",
    risks: {},
    forecasts: { 20: [20, 0, 6, 30, 40, 58], 25: [20, 0, 6, 30, 40, 59] },
    elapsed_us: 3,
    feedback: null,
  }));
  render(<Forecast service="database" items={items} />);
  fireEvent.change(screen.getByLabelText("Metric"), { target: { value: "5" } });
  const svg = screen.getByRole("img", { name: /Pool utilization/ });
  expect(svg.querySelectorAll("circle")).toHaveLength(5);
  expect(svg.querySelectorAll("line[stroke-dasharray]")).toHaveLength(2);
  expect(screen.getByText("59.00 %")).toBeTruthy();
  expect(screen.getByText("Missing")).toBeTruthy();
});
