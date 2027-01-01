import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import Incidents from "../src/features/incidents/Incidents";
import { account, AccessError } from "../src/services/identity";
import { issue, useIncidentRead } from "../src/features/incidents/data";
import { IncidentDetail } from "../src/features/incidents/IncidentDetail";

vi.mock("../src/services/identity", async (original) => ({
  ...(await original<typeof import("../src/services/identity")>()),
  account: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("refreshes detail, timeline and remediation on tab return within two evidence slots", async () => {
  const base = "/workspaces/team/environments/commerce/incidents";
  const paths = ["/item", "/item/timeline?after=0", "/item/remediations"];
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnMount: false } },
  });
  for (const path of paths)
    cache.setQueryData(["incidents", base, path], "old");
  let active = 0;
  let peak = 0;
  vi.mocked(account).mockImplementation(async () => {
    peak = Math.max(peak, ++active);
    await Promise.resolve();
    active--;
    return "fresh";
  });
  function Read({ path }: { path: string }) {
    return <span>{useIncidentRead<string>(base, path).data}</span>;
  }
  render(
    <QueryClientProvider client={cache}>
      {paths.map((path) => (
        <Read key={path} path={path} />
      ))}
    </QueryClientProvider>,
  );
  expect(account).not.toHaveBeenCalled();
  window.dispatchEvent(new Event("visibilitychange"));
  await vi.waitFor(() => expect(screen.getAllByText("fresh")).toHaveLength(3));
  expect(account).toHaveBeenCalledTimes(3);
  expect(peak).toBe(2);
});

it("distinguishes authentication, stale evidence, timeouts and unavailable services", () => {
  expect(issue(new AccessError(401))).toContain("Sign in again");
  expect(issue(new AccessError(409, "abc12345", "stale"))).toContain("expired");
  expect(issue(new AccessError(503, "abc12345", "query_timeout"))).toContain(
    "timed out",
  );
  expect(issue(new AccessError(503, "abc12345"))).toContain(
    "HTTP 503 · Request abc12345",
  );
  expect(
    issue(new AccessError(503, "abc12345", "untrusted detail")),
  ).not.toContain("untrusted");
  expect(issue(new TypeError("fetch failed"))).toContain(
    "Connection interrupted",
  );
});

it("requires explicit intent, prevents duplicate submission and reloads a conflicting revision", async () => {
  let revision = 9;
  let writes = 0;
  let rejectWrite: (reason: Error) => void = () => {
    throw new Error("Missing write");
  };
  vi.mocked(account).mockImplementation(async (path, method, body) => {
    if (path.includes("/timeline")) return { items: [], next_after: null };
    if (method === "POST") {
      writes++;
      expect(body).toEqual({
        revision: 9,
        change: {
          kind: "transition",
          destination: "investigating",
          reason: "Inspect the evidence",
        },
      });
      return new Promise((_, reject) => {
        rejectWrite = reject;
      });
    }
    return {
      incident: {
        id: "item",
        revision,
        status: "mitigating",
        severity: "high",
        title: "Pool delays",
        services: ["database"],
        tags: [],
        created: 5,
        detected: null,
        owner: null,
      },
      transitions: ["investigating", "resolved"],
      pending_actions: [],
    };
  });
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <MemoryRouter>
      <QueryClientProvider client={cache}>
        <IncidentDetail
          id="item"
          base="/workspaces/team/environments/commerce/incidents"
          wid="team"
          env="commerce"
          canWrite
          members={[]}
          name={() => "Operator"}
          back={() => {}}
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  const operation = await screen.findByLabelText("Operation");
  expect((operation as HTMLSelectElement).value).toBe("");
  fireEvent.change(operation, { target: { value: "transition" } });
  expect(
    (screen.getByLabelText("Destination") as HTMLSelectElement).value,
  ).toBe("");
  fireEvent.change(screen.getByLabelText("Destination"), {
    target: { value: "investigating" },
  });
  fireEvent.change(screen.getByLabelText("Reason and evidence"), {
    target: { value: "Inspect the evidence" },
  });
  const submit = screen.getByRole("button", { name: "Move to Investigating" });
  fireEvent.click(submit);
  fireEvent.click(submit);
  await vi.waitFor(() => expect(writes).toBe(1));
  revision = 10;
  rejectWrite(new AccessError(412, "abcd1234"));
  expect((await screen.findByRole("alert")).textContent).toContain("abcd1234");
  expect((submit as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Load latest revision" }));
  expect(await screen.findByText(/Revision 10/)).toBeTruthy();
  expect((screen.getByLabelText("Operation") as HTMLSelectElement).value).toBe(
    "",
  );
  expect(writes).toBe(1);
});

it("keeps failed queue reads distinct from empty results and retries in the same scope", async () => {
  let offline = true;
  vi.mocked(account).mockImplementation(async (path) => {
    if (path.endsWith("/analytics"))
      return {
        total: 0,
        active: 0,
        reopened: 0,
        by_severity: {},
        acknowledge: { count: 0, mean_seconds: null },
        resolve: { count: 0, mean_seconds: null },
      };
    if (offline) throw new Error("offline");
    return { items: [], next_offset: null };
  });
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <MemoryRouter>
      <QueryClientProvider client={cache}>
        <Incidents
          workspace={{ id: "isolated", role: "demo", name: "Demo" }}
          env="commerce"
          services={["database"]}
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  expect(screen.getByRole("status").textContent).toContain("Loading incidents");
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText("No incidents match this queue.")).toBeNull();
  offline = false;
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(
    await screen.findByText("No incidents match this queue."),
  ).toBeTruthy();
  expect(
    vi
      .mocked(account)
      .mock.calls.every(([path]) =>
        path.startsWith("/workspaces/isolated/environments/commerce/incidents"),
      ),
  ).toBe(true);
});
