import { useQuery } from "@tanstack/react-query";
import { account, AccessError } from "../../services/identity";
import type { Group } from "../investigation/data";

export type Incident = {
  id: string;
  reference: string;
  title: string;
  description: string;
  environment_id: string;
  severity: string;
  status: string;
  owner: string | null;
  services: string[];
  tags: string[];
  created: number;
  detected: number | null;
  acknowledged: number | null;
  resolved: number | null;
  closed: number | null;
  revision: number;
  run_id: string | null;
};
export type Evidence = {
  start_us: number;
  end_us: number;
  latest_receipt: number | null;
  group: Group | null;
  model_version: string | null;
  feature_schema: string;
  algorithm: string;
  health: Record<string, string>;
  potential_paths: Record<string, string[]>;
  span_ids: Record<string, string>;
  recovery: string;
  healthy_samples: {
    service: string;
    event_id: string;
    occurred_us: number;
    received_at: number;
  }[];
  topology_revision: string | null;
};
export type Detail = {
  incident: Incident;
  latest_snapshot: Evidence | null;
  snapshot_revision: number | null;
  transitions: string[];
  assessment: Entry | null;
  postmortem: Entry | null;
  pending_actions: Entry[];
};
export type Entry = {
  revision: number;
  kind: string;
  actor: string;
  recorded: number;
  payload: Record<string, unknown>;
};
export type Queue = { items: Incident[]; next_offset: number | null };
export type History = { items: Entry[]; next_after: number | null };
type Duration = {
  count: number;
  mean_seconds: number | null;
  median_seconds: number | null;
};
export type Analytics = {
  total: number;
  active: number;
  acknowledge: Duration;
  resolve: Duration;
  reopened: number;
  by_severity: Record<string, number>;
};
export const levels = ["critical", "high", "medium", "low"];
export const states = [
  "detected",
  "acknowledged",
  "investigating",
  "mitigating",
  "resolved",
  "closed",
];
export const stamp = (seconds: number | null) =>
  seconds === null
    ? "Unavailable"
    : new Date(seconds * 1000).toISOString().replace("T", " ").slice(0, 19) +
      " UTC";
export const label = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const operator = (s: string | null) =>
  s === null ? "Unassigned" : s === "demo" ? "Demo operator" : s;
export const recoveryMessages = {
  stale: "Health observations have expired. Collect two fresh intervals.",
  incomplete:
    "Recovery is incomplete. Check for degradation or missing observations in Monitoring.",
  unavailable:
    "The original run or its correlated evidence is unavailable. A different run cannot verify this incident.",
  manual_required:
    "Record a manual response with verification set to Verified by operator before resolving.",
};
export function issue(e: Error | null) {
  if (!(e instanceof AccessError))
    return "Connection interrupted. Check API connectivity and review the latest revision before retrying.";
  const messages: Record<number, string> = {
    401: "Your session ended. Sign in again or start a new demo.",
    403: "Your current role cannot perform this operation.",
    404: "This record is unavailable in the selected workspace or environment.",
    409: "This change is blocked. Review the current state and resolution requirements.",
    412: "Another update arrived. Load the latest revision and review the timeline before trying again.",
    413: "This request is too large. Shorten the text and try again.",
    422: "Check the fields, evidence and assignee. Sensitive text cannot be saved.",
    429: "The request or storage limit was reached. Wait a minute and check the incident limits.",
    503: "The API, database or sign-in service is temporarily unavailable. Check connectivity and retry.",
  };
  const reasons: Record<string, string> = {
    ...recoveryMessages,
    policy_denied:
      "The policy check failed. Refresh the review to see the current reason.",
    observing: "Recovery measurements are still pending.",
    telemetry_workspace:
      "The workspace cannot store another interval. Use a fresh demo.",
    telemetry_storage:
      "Storage is full. Recovery cannot be verified until capacity is available.",
    query_capacity: "Both evidence query slots are busy. Retry in a moment.",
    investigation_storage:
      "This incident or workspace has reached its saved investigation limit. Open an existing report.",
    investigation_rate:
      "This workspace started six investigations in the last minute. Wait a minute before starting another.",
    request_rate:
      "Request limit reached. Check the console notice before retrying.",
    query_timeout:
      "The evidence query timed out. Reload the incident and try again.",
  };
  const message =
    e.reason && Object.hasOwn(reasons, e.reason)
      ? reasons[e.reason]
      : (messages[e.status] ??
        "Request failed. Review the latest revision before retrying.");
  return (
    message +
    " (HTTP " +
    e.status +
    (e.requestId ? " · Request " + e.requestId : "") +
    ")"
  );
}
// Returning to the tab refreshes detail, timeline and remediation together.
// Share the two evidence slots across this tab's incident GETs only.
const reads = new Set<Promise<unknown>>();
export async function incidentRead<T>(
  base: string,
  path: string,
  signal: AbortSignal,
) {
  while (reads.size >= 2) {
    // Each failure belongs to its original query, never to the waiting read.
    await Promise.race(reads).catch(() => undefined);
  }
  signal.throwIfAborted();
  const request = account<T>(base + path, "GET", undefined, signal);
  reads.add(request);
  try {
    return await request;
  } finally {
    reads.delete(request);
  }
}

export function useIncidentRead<T>(base: string, path: string, enabled = true) {
  return useQuery({
    queryKey: ["incidents", base, path],
    enabled,
    queryFn: ({ signal }) => incidentRead<T>(base, path, signal),
  });
}
