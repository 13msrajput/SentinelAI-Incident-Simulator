import database from "./evidence/database_pool_exhaustion.json";
import cpu from "./evidence/cpu_saturation.json";
import memory from "./evidence/memory_pressure.json";
import models from "./evidence/models.json";
import manifest from "./evidence/manifest.json";

type Risk = { state: string; score: number | null; threshold: number | null };
export type Span = {
  service: string;
  parent: string | null;
  offset: number;
  ms: number;
  status: string;
  log: string;
  level: string;
  health: string;
};
export type Frame = {
  latency: number;
  pressure: number;
  requests: number;
  errors: number;
  score: number;
  threshold: number;
  severity: string;
  trace: Span[];
  forecast: Record<string, number>;
  predictionStatus: string;
  risk: Record<string, Risk>;
};
export type Claim = {
  section: string;
  text: string;
  title: string;
  fields: Record<string, unknown>;
};
export type Scenario = Omit<
  typeof database,
  "samples" | "paths" | "report" | "ranking" | "key"
> & {
  key: Exclude<keyof typeof manifest.files, "models">;
  samples: Frame[];
  paths: Record<string, string[]>;
  report: Omit<typeof database.report, "claims"> & { claims: Claim[] };
  ranking: {
    service: string;
    score: number;
    missing: string[];
    conflict: string[];
  }[];
};
export const scenarios = [database, cpu, memory] as Scenario[];
export { models, manifest };
export const label = (s: string) =>
  s
    .replaceAll("_", " ")
    .replace(/^./, (c) => c.toUpperCase())
    .replace(/^Cpu/, "CPU");
export const clock = (i: number) =>
  [Math.floor((i * 5) / 60), (i * 5) % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
export const pct = (n: number) => (100 * n).toFixed(1) + "%";
export const bad = (s: Span) => s.health !== "healthy";
export type Position = {
  run: Scenario;
  i: number;
  frame: Frame;
  seek: (i: number) => void;
};
export const metrics = ["latency", "pressure", "score", "errors"] as const;
export type Metric = (typeof metrics)[number];
export function reading(s: Frame, m: Metric) {
  switch (m) {
    case "errors":
      return s.requests ? (s.errors / s.requests) * 100 : 0;
    default:
      return s[m];
  }
}
export const unit = (m: Metric) =>
  m === "latency" ? "ms" : m === "score" ? "" : "%";
export const title = (r: Scenario, m: Metric) =>
  ({
    latency: "Mean latency",
    pressure: label(r.metric),
    score: "Anomaly score",
    errors: "Request errors",
  })[m];
export const value = (f: Frame, m: Metric) =>
  reading(f, m).toFixed(m === "score" ? 3 : 2);
export function phase(r: Scenario, i: number) {
  return i < r.onset
    ? "Healthy baseline"
    : i < r.review
      ? "Fault detected"
      : i === r.review
        ? "Approval & release"
        : i < r.verification.at(-1)!
          ? "Verifying recovery"
          : "Recovery verified";
}
