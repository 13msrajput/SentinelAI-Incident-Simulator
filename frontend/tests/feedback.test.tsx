import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { Health, History } from "../src/features/Health";
import { type Run } from "../src/services/probes";
afterEach(cleanup);
describe("foundation views", () => {
  it("labels an empty history", () => {
    render(<History runs={[]} />);
    expect(screen.getByText("No completed runs")).toBeTruthy();
  });
  it("reserves the pending checks", () => {
    render(
      <MemoryRouter>
        <Health />
      </MemoryRouter>,
    );
    expect(screen.getByText("Checking system")).toBeTruthy();
  });
  it("distinguishes live process and failed storage", () => {
    const run: Run = {
      time: 1,
      results: [
        {
          key: "health",
          state: "passed",
          status: 200,
          duration: 1,
          id: null,
          time: 1,
        },
        {
          key: "ready",
          state: "failed",
          status: 503,
          duration: 2,
          id: null,
          time: 1,
        },
      ],
    };
    render(
      <MemoryRouter initialEntries={["/?probe=ready"]}>
        <Health run={run} />
      </MemoryRouter>,
    );
    expect(screen.getByText("Attention required")).toBeTruthy();
    expect(screen.getByText("503")).toBeTruthy();
    expect(screen.getByText(/Check the database migration/)).toBeTruthy();
  });
});
