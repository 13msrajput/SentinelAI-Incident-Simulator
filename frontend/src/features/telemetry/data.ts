export type Point = {
  at: number;
  service_id: string;
  measures: Record<string, number>;
};
export type Overview = {
  items: Point[];
  health: Record<string, string>;
  bucket_seconds: number;
  latest_us: number | null;
  latest_received_at: number | null;
};
export type Fault = {
  scenario: string;
  origin: string;
  symptom: string;
  affected: string[];
  start_step: number;
  duration: number;
};
export type Run = {
  id: string;
  started: number;
  seed: number;
  pattern: string;
  step: number;
  version: number;
  state: string;
  fault: Fault | null;
};
export type Capacity = { remaining: number; tick: number; start: number };
export type SimulationUpdate = Run & { capacity: Capacity };
export type Catalog = {
  capacity: Capacity | null;
  services: string[];
  scenarios: string[];
  run: Run | null;
};
export type LogRow = {
  occurred_at: string;
  event_id: string;
  service_id: string;
  severity: string;
  trace_id: string | null;
  span_id: string | null;
  correlation_id: string | null;
  attributes: Record<string, string>;
  payload: { message: string };
};
export type Logs = { items: LogRow[]; next_cursor: string | null };
export const signals = [
  { id: "latency_mean", label: "Mean latency", unit: "ms" },
  { id: "request_rate", label: "Throughput", unit: "req/s" },
  { id: "error_rate", label: "Error rate", unit: "%" },
  { id: "cpu_utilization", label: "CPU utilization", unit: "%" },
  { id: "memory_utilization", label: "Memory utilization", unit: "%" },
  { id: "pool_utilization", label: "Pool utilization", unit: "%" },
];
export function reading(p: Point, id: string) {
  const m = p.measures;
  return id === "error_rate"
    ? m.request_count && m.error_count !== undefined
      ? (100 * m.error_count) / m.request_count
      : undefined
    : m[id];
}
export const clock = (seconds: number) =>
  new Date(seconds * 1000).toISOString().slice(11, 19);
export const label = (text: string) => text.replaceAll("_", " ");
