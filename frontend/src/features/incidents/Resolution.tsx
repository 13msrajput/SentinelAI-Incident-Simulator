import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { account, AccessError } from "../../services/identity";
import type { Run } from "../telemetry/data";
import {
  type Incident,
  issue,
  recoveryMessages,
  stamp,
  useIncidentRead,
} from "./data";

type Check = {
  revision: number;
  checked_at: number;
  state: "verified" | keyof typeof recoveryMessages;
  valid_until: number | null;
  latest_receipt: number | null;
  run_state: string | null;
  run_version: number | null;
};

export function Resolution({
  incident,
  base,
  wid,
  disabled,
  refresh,
  clearFeedback,
}: {
  incident: Incident;
  base: string;
  wid: string;
  disabled: boolean;
  refresh: () => void;
  clearFeedback: () => void;
}) {
  const check = useIncidentRead<Check>(base, "/" + incident.id + "/resolution");
  const cache = useQueryClient();
  const [now, setNow] = useState(Date.now);
  const [remaining, setRemaining] = useState(0);
  const result = check.data;
  const conflict = result && result.revision !== incident.revision;
  const tick = useMutation({
    networkMode: "always",
    mutationFn: (version: number) =>
      account<Run>(
        "/workspaces/" + wid + "/simulation-runs/" + incident.run_id,
        "POST",
        { action: "tick", version },
      ),
    onSuccess: async () => {
      await cache.invalidateQueries({
        queryKey: [wid, incident.environment_id, "catalog"],
      });
      const latest = await check.refetch();
      setRemaining((count) =>
        latest.isError ||
        latest.data?.run_state !== "running" ||
        latest.data.revision !== incident.revision
          ? 0
          : Math.max(0, count - 1),
      );
    },
    onError: () => setRemaining(0),
  });
  const advance = tick.mutate;
  const collecting = remaining > 0 || tick.isPending;
  const version = result?.run_version;
  useEffect(() => {
    if (
      !remaining ||
      tick.isPending ||
      check.isFetching ||
      disabled ||
      conflict ||
      version == null
    )
      return;
    const timeout = window.setTimeout(() => {
      if (document.hidden) setRemaining(0);
      else advance(version);
    }, 5500);
    return () => clearTimeout(timeout);
  }, [
    advance,
    remaining,
    tick.isPending,
    check.isFetching,
    disabled,
    conflict,
    version,
  ]);
  useEffect(() => {
    if (!result?.valid_until) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [result?.valid_until]);
  const seconds = result?.valid_until
    ? Math.max(
        0,
        Math.floor(
          result.valid_until -
            result.checked_at -
            Math.max(0, now - check.dataUpdatedAt) / 1000,
        ),
      )
    : null;
  const state = seconds === 0 ? "stale" : result?.state;
  const busy = disabled || collecting || check.isFetching;
  function recheck() {
    clearFeedback();
    tick.reset();
    void check.refetch();
  }
  return (
    <div className="inc-form inc-resolution">
      <h4>Resolution check</h4>
      {incident.run_id && (
        <p>
          Two consecutive scored intervals must be healthy and anomaly-free for
          every affected service. Each receipt expires after 30 seconds.
        </p>
      )}
      {check.isError ? (
        <p role="alert">{issue(check.error)}</p>
      ) : conflict ? (
        <div role="alert">
          The timeline has changed. Review the new revision before resolving.{" "}
          <button type="button" onClick={refresh}>
            Load latest revision
          </button>
        </div>
      ) : (
        <p role="status">
          {collecting
            ? "Collecting observations from this run. Keep this view visible."
            : check.isFetching || !state
              ? "Checking recovery…"
              : state === "verified"
                ? seconds === null
                  ? "Operator verification recorded."
                  : "Recovery verified · " + seconds + " s remaining"
                : recoveryMessages[state]}
        </p>
      )}
      {result?.latest_receipt && (
        <small>Latest health receipt · {stamp(result.latest_receipt)}</small>
      )}
      {result?.run_state === "paused" && (
        <p>
          Resume the original run in Monitoring to collect more observations.
        </p>
      )}
      {result?.run_state === "stopped" && (
        <p>This run has stopped. It cannot produce new observations.</p>
      )}
      {tick.isError && (
        <p role="alert">
          {tick.error instanceof AccessError && tick.error.status === 412
            ? "Simulator state changed. Check recovery again."
            : issue(tick.error)}
        </p>
      )}
      {!conflict && (
        <div className="inc-links">
          <button type="button" disabled={busy} onClick={recheck}>
            Check again
          </button>
          {result?.run_state === "running" &&
            !check.isError &&
            state !== "verified" &&
            state !== "unavailable" && (
              <button
                type="button"
                disabled={busy || tick.isError}
                onClick={() => {
                  clearFeedback();
                  setRemaining(2);
                }}
              >
                Collect fresh observations
              </button>
            )}
        </div>
      )}
      {result?.run_state === "running" && state !== "verified" && (
        <small>
          Collection advances this simulator by up to two intervals. It does not
          change the lifecycle state.
        </small>
      )}
      <button
        className="inc-save"
        disabled={
          busy ||
          !!conflict ||
          tick.isError ||
          check.isError ||
          state !== "verified"
        }
      >
        Resolve incident
      </button>
    </div>
  );
}
