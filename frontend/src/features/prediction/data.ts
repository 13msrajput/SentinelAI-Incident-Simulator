export const metrics = [
  ["latency_ms", "Mean latency", "ms"],
  ["error_pct", "Error rate", "%"],
  ["requests_per_second", "Request rate", "req/s"],
  ["cpu_pct", "CPU utilization", "%"],
  ["memory_pct", "Memory utilization", "%"],
  ["pool_pct", "Pool utilization", "%"],
] as const;
export function title(name: string) {
  return (
    metrics.find(([key]) => key === name)?.[1] ??
    (name === "pressure" ? "Traffic pressure" : "Latency degradation")
  );
}
export const stamp = (at: number) =>
  new Date(at * 1000).toISOString().slice(11, 19);
export const pct = (v: number) => (v * 100).toFixed(1) + "%";
export type Estimate = {
  state: string;
  score: number | null;
  opened: number | null;
  threshold: number | null;
  reasons: string[];
};
export type Point = {
  at: number;
  observed: number[] | null;
  version: string;
  status: string;
  forecasts: Record<string, number[]>;
  risks: Record<string, Estimate>;
  elapsed_us: number;
  feedback: string | null;
};
export type Shift = {
  name: string;
  kind: string;
  count: number;
  reference_count: number;
  value: number | null;
  baseline: number | null;
  warning: boolean;
};
export type Outlook = {
  active: string;
  status: string;
  age: number | null;
  items: Point[];
  next_before: number | null;
  shifts: Shift[];
};
export type Result = {
  algorithm: string;
  threshold: number;
  precision: number;
  recall: number;
  f1: number;
  fpr: number;
  brier: number;
  ece: number;
  average_precision: number;
  roc_auc: number;
  false_alerts_per_service_hour: number;
  matrix: [[number, number], [number, number]];
  leads: Record<string, number>;
  bins: { bin: number; n: number; predicted: number; observed: number }[];
};
export type Release = {
  version: string;
  sha256: string;
  bytes: number;
  status: string;
  verified: boolean;
  risks: Record<"degradation" | "pressure", Result>;
};
export type Ledger = {
  dataset: string;
  dataset_sha256: string;
  trained: string;
  releases: Release[];
  name: string;
  schema_id: string;
  horizon: number;
  limitations: string;
  config: Record<string, unknown>;
  methods: Record<string, Record<string, string>>;
  forecasts: Record<
    string,
    Record<string, Record<string, { mae: number; rmse: number }>>
  >;
  comparison: Record<string, Record<string, Result>>;
};
export type Registry = {
  active: string;
  revision: number;
  ledger: Ledger | null;
  can_manage: boolean;
  history: {
    revision: number;
    created: number;
    version: string;
    action: string;
    id: string;
  }[];
};
