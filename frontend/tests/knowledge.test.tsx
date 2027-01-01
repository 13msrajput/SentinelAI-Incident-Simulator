import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ReportView, type Report } from "../src/features/knowledge/Reader";

afterEach(cleanup);
it("shows the actual fallback and opens literal text from a saved source", () => {
  const report: Report = {
    revision: 4,
    snapshot: null,
    mode: "deterministic",
    model: null,
    model_digest: null,
    provider_status: "Local inference disabled",
    retrieval: "tfidf-v1",
    generator: "incident-reader-v1",
    highlights: [0],
    claims: [
      {
        section: "Executive summary",
        text: "Incident was detected.",
        citation: "incident/4",
      },
    ],
    sources: {
      "incident/4": {
        title: "Incident projection",
        fields: { title: "<b>Example</b>" },
      },
    },
    gaps: ["No correlated snapshot."],
    duration_ms: {},
    usage: {},
  };
  render(<ReportView report={report} />);
  expect(screen.getByText(/Local inference disabled/)).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: /Inspect source/ }));
  expect(screen.getByText("<b>Example</b>").tagName).toBe("DD");
  expect(screen.getByText("No correlated snapshot.")).toBeDefined();
});
