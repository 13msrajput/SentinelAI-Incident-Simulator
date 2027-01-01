import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Investigation from "../src/features/investigation/Investigation";
import { account } from "../src/services/identity";

vi.mock("../src/services/identity", () => ({ account: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
it("offers a retry after the snapshot fails and opens an empty trace search", async () => {
  const mock = vi.mocked(account);
  let rejectRead: () => void = () => {};
  mock.mockImplementationOnce(
    () =>
      new Promise((_, reject) => {
        rejectRead = () => reject(new Error("offline"));
      }),
  );
  const graph = { nodes: [], edges: [], start_us: 0, end_us: 0 };
  mock
    .mockResolvedValueOnce({
      graph,
      groups: [],
      group_count: 0,
      version: "fixture",
    })
    .mockResolvedValue({ items: [], next_offset: null, end_us: 0 });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <MemoryRouter initialEntries={["/monitor?view=traces"]}>
      <QueryClientProvider client={client}>
        <Investigation
          wid="fixture"
          env="commerce"
          service="gateway"
          minutes="1"
          choose={() => {}}
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  expect(screen.getByRole("status").textContent).toMatch(
    /Loading investigation/,
  );
  rejectRead();
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry investigation" }),
  );
  expect(await screen.findByText("No matching traces.")).toBeTruthy();
  expect(
    mock.mock.calls.every(([url]) =>
      url.startsWith("/workspaces/fixture/investigation"),
    ),
  ).toBe(true);
});
