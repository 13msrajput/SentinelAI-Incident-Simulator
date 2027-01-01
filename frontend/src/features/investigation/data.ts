import { useQuery } from "@tanstack/react-query";
import { incidentRead } from "../incidents/data";
import type { LogRow } from "../telemetry/data";

export type Node = {
  service: string;
  kind: string;
  state: string;
  observed_us: number | null;
};
export type Edge = {
  caller: string;
  dependency: string;
  declared: boolean;
  samples: number;
  errors: number;
  mean_ms: number | null;
  last_us: number | null;
};
export type Graph = {
  nodes: Node[];
  edges: Edge[];
  start_us: number;
  end_us: number;
};
export type Impact = {
  paths: Record<string, string[]>;
  states: Record<string, string>;
};
type Signal = {
  event_id: string;
  at: number;
  trace: string | null;
  log_id: string | null;
  score: number;
  threshold: number;
  latency_ms: number;
  error_pct: number;
  saturated: boolean;
  span_error: boolean;
};
export type Candidate = {
  service: string;
  score: number;
  first: number;
  signal: Signal;
  paths: Record<string, string[]>;
  missing: string[];
  conflict: string[];
};
export type Group = {
  key: string;
  opened: number;
  last: number;
  recovered: number | null;
  services: string[];
  count: number;
  candidates: Candidate[];
  state: string;
};
export type Snapshot = {
  graph: Graph;
  groups: Group[];
  group_count: number;
  version: string;
};
export type Span = {
  id: string;
  event_id: string;
  parent: string | null;
  depth: number;
  service: string;
  operation: string;
  status: string;
  duration_us: number;
  start_us: number;
  contribution_us: number | null;
  self_us: number | null;
  attributes: Record<string, string>;
  correlation: string | null;
};
export type Trace = {
  trace_id: string;
  duration_us: number;
  start_us: number;
  state: string;
  issues: string[];
  spans: Span[];
  logs: LogRow[];
  log_limit_reached: boolean;
  anomalies: string[];
};
export type TracePage = {
  items: {
    trace_id: string;
    start_us: number;
    duration_us: number;
    spans: number;
    errors: number;
  }[];
  next_offset: number | null;
  end_us: number;
};
export type Evidence = {
  event_id: string;
  service_id: string;
  occurred_at: string;
  trace_id: string | null;
  payload: {
    type: string;
    message?: string;
    name?: string;
    value?: number;
    unit?: string;
  };
};
export const ms = (us: number) =>
  (us / 1000).toLocaleString(undefined, { maximumFractionDigits: 2 }) + " ms";
export const utc = (us: number) =>
  new Date(us / 1000).toISOString().slice(11, 23) + " UTC";
export function useRead<T>(
  base: string,
  path: string,
  scope: string,
  enabled = true,
) {
  return useQuery({
    queryKey: ["investigation", base, path, scope],
    enabled,
    queryFn: ({ signal }) => incidentRead<T>(base, path + "?" + scope, signal),
    refetchOnWindowFocus: false,
  });
}
