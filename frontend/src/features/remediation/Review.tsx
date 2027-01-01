import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { dialogFocus } from "../../components/dialogFocus";
import { useMutation, useQueryClient, useQuery } from "@tanstack/react-query";
import { account } from "../../services/identity";
import {
  type Incident,
  issue,
  label,
  stamp,
  incidentRead,
} from "../incidents/data";
import "./review.css";

export type Sample = {
  service: string;
  at: number;
  received: number;
  latency_ms: number;
  errors_pct: number;
  requests_s: number;
  cpu_pct: number;
  memory_pct: number;
  pool_pct: number | null;
  health: string;
  score: number;
  threshold: number;
  sources: Record<string, string>;
};
type Plan = {
  reference: string;
  incident_revision: number;
  run: string;
  run_version: number;
  step: number;
  target: string;
  hypothesis: string;
  action: string;
  effect: string;
  risk: string;
  uncertainty: string;
  before: Sample;
  verification: string;
  rollback: string;
  affected: string[];
  guide: string;
  excerpt: string;
  symptom: string;
  detector: string;
  trace: string;
  log_id: string;
  span_id: string;
  snapshot: number;
  topology: string;
  path: string[];
};
type Outcome = {
  status: string;
  reason: string;
  count: number;
  samples: Sample[];
  failed_services: string[];
  health_sources: Record<string, string[]>;
};
type Policy = {
  policy: string;
  decision: string;
  reason: string;
  approval: string;
  preconditions: string[];
  can_request: boolean;
  can_cancel: boolean;
  can_decide: boolean;
  can_release: boolean;
};
type Receipt = {
  state: string;
  reason: string;
  actor: string;
  recorded_us: number;
  request_id: string;
  facts: {
    attempt: string | null;
    duration_ms: number | null;
    failure: string | null;
    verification: Outcome | null;
    decision: Policy | null;
  };
};
type Proposal = {
  id: string;
  revision: number;
  proposal: Plan;
  digest: string;
  state: string;
  expires: number;
  history: Receipt[];
};
type View = {
  briefing: {
    id: string;
    revision: number;
    snapshot: number;
    citation: string;
    mode: string;
  } | null;
  policy: Policy;
  checked: number;
  review_seconds: number;
  approval_seconds: number;
  run_state: string | null;
  run_version: number | null;
  digest: string | null;
  recommendation: Plan | null;
  verification: Outcome | null;
  records: Proposal[];
};

const title = (s: string) => label(s.replaceAll("_", " "));
const operations = {
  approve: "Approve",
  reject: "Reject",
  cancel: "Cancel proposal",
  release: "Release to executor",
};
type Operation = keyof typeof operations;
const confirmation = {
  approve: "Confirm approval",
  reject: "Confirm rejection",
  cancel: "Confirm cancellation",
  release: "Confirm release",
};

export function Comparison({
  before,
  after,
}: {
  before: Sample;
  after: Sample[];
}) {
  const readings = [before, ...after];
  const rows: [string, (s: Sample) => number | string | null][] = [
    ["Health", (s) => s.health],
    ["Latency · ms", (s) => s.latency_ms],
    ["Errors · %", (s) => s.errors_pct],
    ["Requests/s", (s) => s.requests_s],
    ["CPU · %", (s) => s.cpu_pct],
    ["Memory · %", (s) => s.memory_pct],
    ["Pool · %", (s) => s.pool_pct],
    ["Anomaly score", (s) => s.score.toFixed(4)],
    ["Threshold", (s) => s.threshold.toFixed(4)],
  ];
  return (
    <div
      className="rm-table"
      tabIndex={0}
      role="region"
      aria-label="Service measurements"
    >
      <table>
        <caption>{before.service} · 5 s intervals</caption>
        <thead>
          <tr>
            <th scope="col">Signal</th>
            {readings.map((s, j) => (
              <th scope="col" key={s.at}>
                {j ? "After " + j : "Before"}
                <br />
                <small>{stamp(s.at).slice(11)}</small>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows
            .filter(([, get]) => get(before) !== null)
            .map(([name, get]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                {readings.map((s) => {
                  const val = get(s);
                  return (
                    <td
                      key={s.at}
                      data-health={name === "Health" ? s.health : undefined}
                    >
                      {typeof val === "number" ? val.toFixed(2) : val}
                    </td>
                  );
                })}
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  );
}

function Evidence({ plan, after }: { plan: Plan; after: Sample[] }) {
  return (
    <div className="rm-stack">
      <h3>{plan.hypothesis}</h3>
      <p>{plan.uncertainty}</p>
      <Comparison before={plan.before} after={after} />
      <details>
        <summary>Inspect sources and runbook</summary>
        <p>
          Incident snapshot r{plan.snapshot} · Live candidate measurement{" "}
          <code>{plan.symptom}</code>
        </p>
        <p>
          Dependency impact · {plan.path.join(" → ")}. Services under
          observation include {plan.affected.join(", ")}.
        </p>
        <p>
          Detector · {plan.detector} · Trace <code>{plan.trace}</code>
        </p>
        <p>
          Error log <code>{plan.log_id}</code> · Failed span{" "}
          <code>{plan.span_id}</code>
        </p>
        <p>
          Topology digest · <code>{plan.topology}</code>
        </p>
        <p>
          Simulator guide · <code>{plan.guide}</code>
        </p>
        <blockquote>{plan.excerpt}</blockquote>
        {[plan.before, ...after].map((s) => (
          <details key={s.at}>
            <summary>Source IDs · {stamp(s.at)}</summary>
            <p>Received {stamp(s.received)}</p>
            {Object.entries(s.sources).map(([k, v]) => (
              <p key={k}>
                {title(k)} · <code>{v}</code>
              </p>
            ))}
          </details>
        ))}
      </details>
    </div>
  );
}

function History({ record }: { record: Proposal }) {
  const last = record.history.at(-1);
  return (
    <details>
      <summary>
        {title(record.state)} · {record.proposal.target} ·{" "}
        {stamp(record.history[0] ? record.history[0].recorded_us / 1e6 : null)}
      </summary>
      <p>
        Proposal <code>{record.id}</code> · r{record.revision}
      </p>
      <p>
        Proposal digest · <code>{record.digest}</code>
      </p>
      <ol className="inc-history">
        {record.history.map((e) => (
          <li key={e.state}>
            <strong>
              {title(e.state)} · {stamp(e.recorded_us / 1e6)}
            </strong>
            <span>
              {e.actor} · {e.reason}
            </span>
            {e.facts.decision && (
              <span>
                Policy · {e.facts.decision.decision} · {e.facts.decision.reason}
              </span>
            )}
            {e.facts.failure && <span>Failure · {title(e.facts.failure)}</span>}
            {e.facts.attempt && (
              <small>
                Attempt {e.facts.attempt}{" "}
                {e.facts.duration_ms !== null &&
                  " · " + e.facts.duration_ms.toFixed(1) + " ms"}
              </small>
            )}
            <small>Request {e.request_id}</small>
          </li>
        ))}
      </ol>
      <Evidence
        plan={record.proposal}
        after={last?.facts.verification?.samples ?? []}
      />
    </details>
  );
}

export function secondsLeft(
  expires: number,
  checked: number,
  elapsedMs: number,
) {
  return Math.max(
    0,
    Math.floor(expires - checked - Math.max(0, elapsedMs) / 1000),
  );
}
function Confirm({
  clock,
  blocked,
  limit,
  operation,
  record,
  onClose,
  submit,
}: {
  clock: React.ReactNode;
  blocked: boolean;
  limit: number;
  operation: Operation;
  record: Proposal;
  onClose: () => void;
  submit: (reason: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const reasonField = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = dialog.current!;
    el.showModal();
    reasonField.current?.focus();
    return () => el.close();
  }, []);
  useLayoutEffect(() => {
    // Disabling the focused confirmation can send focus to the document body.
    const active = document.activeElement;
    if (
      blocked &&
      (!dialog.current?.contains(active) || active?.matches(":disabled"))
    ) {
      reasonField.current?.focus();
    }
  }, [blocked]);
  const plan = record.proposal;
  return (
    <dialog
      ref={dialog}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      aria-labelledby="rm-confirm"
      {...dialogFocus}
    >
      <form
        className="inc-form"
        onSubmit={(event) => {
          event.preventDefault();
          const reason = String(
            new FormData(event.currentTarget).get("reason"),
          ).trim();
          if (blocked) return;
          if (reason.length >= 4) submit(reason);
          else {
            const field = event.currentTarget.querySelector("textarea");
            field?.setCustomValidity(
              "Enter at least four non-space characters.",
            );
            field?.reportValidity();
          }
        }}
      >
        <h2 id="rm-confirm">
          {operations[operation]} · {plan.target}
        </h2>
        <p>
          {plan.reference} · r{plan.incident_revision} · {plan.action} · step{" "}
          {plan.step}
        </p>
        <p>
          {operation === "release"
            ? "The executor will end the fault and collect up to three intervals. This cannot be undone."
            : operation === "approve"
              ? `Approval lasts up to ${limit} seconds. Release is separate.`
              : "This ends the proposal without changing the simulator."}
        </p>
        <p>
          <strong>Effect</strong> · {plan.effect}
        </p>
        <p>
          <strong>Risk</strong> · {plan.risk}
        </p>
        {clock}
        {blocked && (
          <p role="alert">
            Confirmation unavailable. Return to the review and check the latest
            policy.
          </p>
        )}
        <label>
          Decision reason
          <textarea
            ref={reasonField}
            name="reason"
            onInput={(e) => e.currentTarget.setCustomValidity("")}
            required
            minLength={4}
            maxLength={512}
            placeholder="Record the evidence behind your decision"
          />
        </label>
        <div className="inc-links">
          <button type="button" onClick={onClose}>
            Go back
          </button>
          <button disabled={blocked} className="inc-save">
            {confirmation[operation]}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function decision(
  record: Proposal,
  operation: Operation | "verify",
  reason: string,
) {
  return {
    path: "/" + record.id,
    body: {
      operation,
      revision: record.revision,
      digest: record.digest,
      reason,
      request_key: crypto.randomUUID(),
    },
  };
}

export function Review({
  base,
  incident,
  wid,
  canWrite,
}: {
  base: string;
  incident: Incident;
  wid: string;
  canWrite: boolean;
}) {
  const suffix = "/" + incident.id + "/remediations";
  // Keep the most conservative mapping between server seconds and this tab's
  // monotonic clock. A slower response or refresh cannot renew a deadline.
  const serverOffset = useRef(-Infinity);
  const read = useQuery({
    queryKey: ["incidents", base, suffix],
    queryFn: async ({ signal }) => {
      const started = performance.now();
      const data = await incidentRead<View>(base, suffix, signal);
      signal.throwIfAborted();
      serverOffset.current = Math.max(
        serverOffset.current,
        data.checked - started / 1000,
      );
      return { ...data, started: (data.checked - serverOffset.current) * 1000 };
    },
  });
  const cache = useQueryClient();
  const [dialog, open] = useState<{
    op: Operation;
    r: Proposal;
    trigger: HTMLButtonElement;
  } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const restore = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const target = restore.current;
    if (dialog || !target) return;
    restore.current = null;
    // An expired or submitted action may disappear. Never focus its successor.
    (target.isConnected && !target.matches(":disabled")
      ? target
      : heading.current
    )?.focus();
  }, [dialog]);
  const [dry, setDry] = useState(false);
  const [remaining, collect] = useState(0);
  const [now, setNow] = useState(() => performance.now());
  const [retried, setRetried] = useState(false);
  const data = read.data;
  const record = data?.records[0];
  const verifying = record?.state === "verifying";
  const waiting =
    record && ["awaiting_approval", "approved"].includes(record.state);
  const change = useMutation({
    networkMode: "always",
    retry: false,
    mutationFn: async (action: { path: string; body: object }) => {
      if (action.path === "tick") {
        await account(
          "/workspaces/" + wid + "/simulation-runs/" + incident.run_id,
          "POST",
          action.body,
        );
        return null;
      }
      return account<Proposal>(
        base + suffix + action.path,
        "POST",
        action.body,
      );
    },
    onSuccess: async (result) => {
      setDry(false);
      setRetried(false);
      if (result?.state === "awaiting_approval")
        void cache.invalidateQueries({
          queryKey: ["workspace-tools", base, "/activity"],
        });
      await read.refetch();
      if (
        !result ||
        ["verifying", "succeeded", "failed"].includes(result.state)
      ) {
        await cache.invalidateQueries({
          queryKey: ["incidents", base, "/" + incident.id],
          exact: true,
        });
        await cache.invalidateQueries({
          predicate: (query) =>
            query.queryKey[0] === "incidents" &&
            query.queryKey[1] === base &&
            String(query.queryKey[2]).startsWith(
              "/" + incident.id + "/timeline",
            ),
        });
        await cache.invalidateQueries({
          queryKey: [wid, "commerce", "catalog"],
        });
      }
      if (result?.state === "verifying") collect(2);
      else if (!result) collect((n) => Math.max(n - 1, 0));
      else collect(0);
    },
    onError: () => collect(0),
  });
  const busy = change.isPending || read.isFetching;
  const mutate = change.mutate;
  useEffect(() => {
    if (!waiting && !verifying && !data?.recommendation) return;
    const update = () => setNow(performance.now());
    const timer = window.setInterval(update, 500);
    document.addEventListener("visibilitychange", update);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [waiting, verifying, data?.recommendation]);
  const outcome = data?.verification;
  useEffect(() => {
    if (
      busy ||
      dialog ||
      !record ||
      !verifying ||
      !outcome ||
      !canWrite ||
      read.isError ||
      change.isError
    )
      return;
    if (outcome.status !== "pending") {
      const t = window.setTimeout(() => {
        if (!document.hidden)
          mutate(decision(record, "verify", "Record measured recovery result"));
      }, 100);
      return () => clearTimeout(t);
    }
    if (!remaining || !data?.run_version) return;
    const version = data.run_version;
    const t = window.setTimeout(() => {
      if (document.hidden) collect(0);
      else mutate({ path: "tick", body: { action: "tick", version } });
    }, 5500);
    return () => clearTimeout(t);
  }, [
    busy,
    dialog,
    record,
    verifying,
    outcome,
    canWrite,
    read.isError,
    change.isError,
    remaining,
    data?.run_version,
    mutate,
  ]);
  if (read.isPending)
    return <p role="status">Checking current evidence and policy…</p>;
  if (read.isError)
    return (
      <p role="alert">
        {issue(read.error)}{" "}
        <button
          disabled={read.isFetching}
          onClick={() => {
            setRetried(true);
            void read.refetch();
          }}
        >
          {read.isFetching ? "Retrying…" : "Retry review"}
        </button>
      </p>
    );
  const view = read.data;
  const policy = view.policy;
  const plan = view.recommendation ?? record?.proposal;
  const result = outcome ?? record?.history.at(-1)?.facts.verification;
  const evidenceEnd = plan ? plan.before.received + view.review_seconds : 0;
  const closes = waiting ? Math.min(record.expires, evidenceEnd) : evidenceEnd;
  const seconds = secondsLeft(closes, view.checked, now - view.started);
  const expired = !!waiting && seconds === 0;
  const clock =
    plan && (waiting || view.recommendation) ? (
      <div className="deadline" data-urgent={seconds <= 15}>
        <strong role="timer">
          {seconds > 0
            ? (record?.state === "approved" ? "Release" : "Review") +
              " closes in " +
              seconds +
              " s"
            : "Review window elapsed"}
        </strong>
        <span>
          Evidence received {stamp(plan.before.received)} · Expires{" "}
          {stamp(evidenceEnd)}
        </span>
        {record?.state === "approved" && (
          <span>Approval valid until {stamp(closes)}</span>
        )}
        {!seconds && (
          <span>
            Refresh the review. Record expiry if required, then collect a fresh
            interval in Monitoring and repeat the dry run.
          </span>
        )}
      </div>
    ) : null;
  const state = expired
    ? "Expired"
    : record
      ? title(record.state)
      : plan
        ? "Recommended"
        : "Insufficient evidence";
  const act = (op: Operation) =>
    record && (
      <button
        disabled={busy || !!change.error}
        className={op === "approve" || op === "release" ? "inc-save" : ""}
        onClick={(event) =>
          open({ op, r: record, trigger: event.currentTarget })
        }
      >
        {operations[op]}
      </button>
    );
  const refresh = async () => {
    setRetried(change.isError);
    change.reset();
    collect(0);
    const checked = await read.refetch();
    setDry(checked.isSuccess);
  };
  return (
    <section aria-label="Remediation review" className="rm-stack">
      <div className="inc-head">
        <div>
          <small>COMMERCE SIMULATOR · DETERMINISTIC</small>
          <h2 ref={heading} tabIndex={-1}>
            {incident.reference} · Recovery review
          </h2>
        </div>
        <strong
          data-state={state}
          className="rm-state"
          role="status"
          key={state}
        >
          {state}
        </strong>
      </div>
      {retried && !busy && !change.isError && (
        <p className="receipt" role="status">
          Review refreshed · {stamp(view.checked)}. Check the current state
          before acting.
        </p>
      )}
      {change.isError && (
        <p role="alert">
          {issue(change.error)} Review the latest state before trying again.
        </p>
      )}
      <div className="rm-grid">
        {plan && <Evidence plan={plan} after={result?.samples ?? []} />}
        <div className="rm-stack inc-form">
          {clock}
          {plan && (
            <>
              <h3>
                {record && !view.recommendation
                  ? "Recorded action"
                  : "Restore simulated traffic"}{" "}
                · {plan.target}
              </h3>
              <p>
                <code>{plan.action}</code> · r{plan.incident_revision} · step{" "}
                {plan.step} · run v{plan.run_version}
              </p>
              <p>
                {plan.effect} {plan.risk}
              </p>
              <p>
                <b>Rollback</b> · {plan.rollback}
              </p>
              <p>
                <b>Verification</b> · {plan.verification}
              </p>
              <details>
                <summary>Bound run and proposal</summary>
                <p>{plan.run}</p>
                <p>{view.digest ?? record?.digest}</p>
              </details>
            </>
          )}
          <div className="rm-policy">
            <h4>
              {record && !waiting ? "New execution policy" : "Policy"} ·{" "}
              {title(policy.decision)}
            </h4>
            <p>
              {expired
                ? "The deadline passed. A new approval is required."
                : policy.reason}
            </p>
            {view.run_state === null && !verifying && (
              <p>
                This incident stays linked to its original run. Use Back to
                queue and select the incident marked Current run to review a new
                fault.
              </p>
            )}
            {!verifying && <p>Required approval · {policy.approval}</p>}
            <details open={dry}>
              <summary>Preconditions · {policy.policy}</summary>
              <ul>
                {policy.preconditions.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </details>
          </div>
          {dry && (
            <p role="status">
              Dry run complete · {stamp(view.checked)}. No simulator changes.
            </p>
          )}

          {verifying && (
            <p role="status">
              <progress
                aria-label="Recovery observations"
                value={result?.count ?? 0}
                max={3}
              />{" "}
              Execution complete · {result?.count ?? 0} of 3 observations. Keep
              this tab visible.
            </p>
          )}
          {result && (
            <div className="rm-policy" role="status">
              <h3>Recovery · {title(result.status)}</h3>
              <p>{result.reason}</p>
              <p>
                Recovery does not resolve the incident. Review the response
                separately.
              </p>
              {!!Object.keys(result.health_sources).length && (
                <details>
                  <summary>Service health citations</summary>
                  {Object.entries(result.health_sources).map(([s, ids]) => (
                    <p key={s}>
                      {s} · <code>{ids.join(", ")}</code>
                    </p>
                  ))}
                </details>
              )}
              {!!result.failed_services.length && (
                <p>Outside thresholds · {result.failed_services.join(", ")}</p>
              )}
            </div>
          )}
          <div className="inc-links">
            <button disabled={busy} onClick={() => void refresh()}>
              {verifying || change.isError ? "Refresh review" : "Dry run"}
            </button>
            {policy.can_request && seconds > 0 && (
              <button
                disabled={busy || !!change.error}
                className="inc-save"
                onClick={() =>
                  mutate({
                    path: "",
                    body: {
                      request_key: crypto.randomUUID(),
                      action: "commerce.restore",
                      digest: view.digest,
                    },
                  })
                }
              >
                Request approval
              </button>
            )}
            {!expired && policy.can_decide && act("approve")}
            {!expired && policy.can_decide && act("reject")}
            {!expired && policy.can_release && act("release")}
            {!expired && policy.can_cancel && act("cancel")}
            {expired && record && canWrite && (
              <button
                disabled={busy}
                onClick={() =>
                  mutate(
                    decision(record, "verify", "Record the expired review"),
                  )
                }
              >
                Record expiry
              </button>
            )}
            {verifying &&
              canWrite &&
              outcome?.status === "pending" &&
              !remaining && (
                <button
                  disabled={busy || !!change.error}
                  onClick={() => collect(2)}
                >
                  Collect observations
                </button>
              )}
          </div>
          {busy && <span role="status">Checking the server…</span>}
        </div>
      </div>
      {view.briefing && (
        <p>
          Related AI investigation · r{view.briefing.revision} ·{" "}
          {title(view.briefing.mode)} · <code>{view.briefing.id}</code> ·{" "}
          <code>{view.briefing.citation}</code>. Historical context only.
        </p>
      )}
      <h3>Lifecycle history</h3>
      {view.records.length ? (
        view.records.map((r) => <History key={r.id} record={r} />)
      ) : (
        <p>No proposals recorded for this incident.</p>
      )}
      {dialog && (
        <Confirm
          clock={clock}
          limit={view.approval_seconds}
          blocked={
            busy ||
            expired ||
            record?.id !== dialog.r.id ||
            record?.revision !== dialog.r.revision ||
            !{
              approve: policy.can_decide,
              reject: policy.can_decide,
              cancel: policy.can_cancel,
              release: policy.can_release,
            }[dialog.op]
          }
          operation={dialog.op}
          record={dialog.r}
          onClose={() => {
            restore.current = dialog.trigger;
            open(null);
          }}
          submit={(reason) => {
            restore.current = heading.current;
            open(null);
            mutate(decision(dialog.r, dialog.op, reason));
          }}
        />
      )}
    </section>
  );
}
