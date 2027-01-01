import { expect, it } from "vitest";
import { secondsLeft } from "../src/features/remediation/Review";
import {
  distinct,
  type Notice,
} from "../src/features/telemetry/WorkspaceTools";
it("never rounds up a partial review second or renews an expired decision", () => {
  expect(secondsLeft(90, 80, 1)).toBe(9);
  expect(secondsLeft(90, 80, 10001)).toBe(0);
  expect(secondsLeft(90, 92, 0)).toBe(0);
  expect(secondsLeft(90, 89, -2000)).toBe(1);
});
it("deduplicates activity by source and incident and bounds history", () => {
  const event: Notice = {
    kind: "resolution",
    source: "2",
    incident: "case",
    reference: "demo",
    title: "Demo",
    severity: "high",
    occurred: 1,
  };
  expect(
    distinct([event, event, { ...event, incident: "other" }]),
  ).toHaveLength(2);
  const history = distinct(
    Array.from({ length: 65 }, (_, i) => ({
      ...event,
      source: String(i),
      occurred: i,
    })),
  );
  expect(history).toHaveLength(50);
  expect(history[0]?.occurred).toBe(64);
});
