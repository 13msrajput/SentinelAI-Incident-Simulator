import type { Notice } from "../telemetry/WorkspaceTools";
import { incidentRead } from "../incidents/data";
import { useEffectEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { account, type Workspace } from "../../services/identity";
import type { Run } from "../telemetry/data";
import { Forecast } from "./Forecast";
import { Models, Performance } from "./Models";
import {
  metrics,
  pct,
  stamp,
  title,
  type Estimate,
  type Registry,
  type Point,
  type Outlook,
  type Shift,
} from "./data";
import "./prediction.css";

const panels = {
  live: "Risk & forecasts",
  drift: "Drift monitoring",
  performance: "Model performance",
  models: "Model registry",
};
type Props = {
  notify?: (rows: Notice[]) => void;
  workspace: Workspace;
  service: string;
  run?: Run | null;
  panel: string;
  interrupted?: boolean;
  select: (key: string) => void;
  monitor: () => void;
  incidents: () => void;
};
const statusLabels: Record<string, string> = {
  normal: "Normal",
  elevated: "Elevated risk",
  high: "High risk",
  observed: "Already observed",
};

function Risk({ estimate, name }: { estimate: Estimate; name: string }) {
  const isPressure = name === "pressure";
  return (
    <div className="risk" data-level={estimate.state}>
      <h3>{title(name)}</h3>
      <div className="outlook-line">
        <strong>
          {estimate.threshold === null && estimate.score !== null
            ? "Baseline only"
            : statusLabels[estimate.state]}
        </strong>
        {estimate.score !== null && <b>{pct(estimate.score)}</b>}
      </div>
      <p>
        {isPressure ? "Request rate ≥ 14 req/s" : "Mean latency ≥ 100 ms"} ·{" "}
        {estimate.state === "observed" ? "current measurement" : "next 10 s"}
      </p>
      {estimate.state === "observed" ? (
        <p>
          Onset scoring paused until the service falls below this threshold.
        </p>
      ) : (
        <>
          {estimate.threshold === null ? (
            <p>
              No reliable advance signal. This rate reflects training history.
            </p>
          ) : (
            <p>Warning from {pct(estimate.threshold)} · High from 65%</p>
          )}
          <details>
            <summary>Prediction evidence</summary>
            {estimate.reasons.map((line) => (
              <p key={line}>{line.replaceAll("_", " ")}</p>
            ))}
            {isPressure && (
              <p>
                Lag 1, 4 and 5 refer to 5, 20 and 25 seconds ago. Mean and
                standard deviation (sd) use six points. Per s measures change
                per second. These splits describe model behavior only.
              </p>
            )}
          </details>
        </>
      )}
    </div>
  );
}

function Drift({ rows }: { rows: Shift[] }) {
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>Drift monitoring</h2>
        <span>Last 60 intervals</span>
      </div>
      <div className="outlook-body">
        <p>
          Distribution checks compare current samples with training frequencies
          at fixed cut points. A gap of 0.30 triggers review. Brier error uses
          only outcomes observed 10 s later and flags increases above 0.05 over
          pooled held-out error.
        </p>
        <div
          className="outlook-scroll"
          role="region"
          tabIndex={0}
          aria-label="Distribution and error checks"
        >
          <table>
            <thead>
              <tr>
                <th>Signal</th>
                <th>Check</th>
                <th>Current n</th>
                <th>Reference n</th>
                <th>Gap / loss</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name + r.kind}>
                  <th>{title(r.name)}</th>
                  <td>{r.kind}</td>
                  <td>{r.count}</td>
                  <td>{r.reference_count}</td>
                  <td>
                    {r.value?.toFixed(3) ?? "—"}
                    {r.baseline !== null && " vs " + r.baseline.toFixed(3)}
                  </td>
                  <td className={r.warning ? "shift-warning" : ""}>
                    {r.value === null
                      ? "Need 20 samples"
                      : r.warning
                        ? r.kind === "Brier"
                          ? "Higher error"
                          : "Drift warning"
                        : "Within limit"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <small>
          Only the active release in this run is included. These checks cannot
          establish concept drift. No automatic retraining or promotion.
        </small>
      </div>
    </section>
  );
}

function History({
  items,
  base,
  run,
  service,
  canReview,
  older,
  newest,
}: {
  items: Point[];
  base: string;
  run: string;
  service: string;
  canReview: boolean;
  older?: () => void;
  newest?: () => void;
}) {
  const cache = useQueryClient();
  const review = useMutation({
    networkMode: "always",
    mutationFn: ({ at, verdict }: { at: number; verdict: string }) =>
      account(base + "/predictions/feedback", "POST", {
        run_id: run,
        service_id: service,
        at,
        verdict,
      }),
    onSuccess: () =>
      void cache.invalidateQueries({
        queryKey: [base.split("/")[2], "commerce", "outlook"],
      }),
  });
  const warnings = items.filter((p) => p.risks.pressure?.opened === p.at);
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>Early warnings</h2>
        <span>Simulated · advisory only</span>
      </div>
      <div className="outlook-body">
        {!warnings.length && <p>No warnings opened in these intervals.</p>}
        {warnings.map((p) => (
          <details key={p.at}>
            <summary>
              {stamp(p.at)} · {statusLabels[p.risks.pressure!.state]} of traffic
              pressure · {pct(p.risks.pressure!.score!)} · {p.version}
            </summary>
            <p>
              Forecast horizon ends at {stamp(p.at + 10)} UTC on the simulation
              clock. Repeated signals share one opening until a 15 s quiet
              period.
            </p>
            {p.risks.pressure!.reasons.map((r) => (
              <p key={r}>{r.replaceAll("_", " ")}</p>
            ))}
            {p.feedback ? (
              <p>Reviewed · {p.feedback.replace("_", " ")}</p>
            ) : (
              canReview && (
                <div>
                  {["useful", "false_alarm"].map((verdict) => (
                    <button
                      key={verdict}
                      disabled={review.isPending}
                      onClick={() => review.mutate({ at: p.at, verdict })}
                    >
                      Mark {verdict.replace("_", " ")}
                    </button>
                  ))}
                </div>
              )
            )}
          </details>
        ))}
        {review.isError && (
          <p role="alert">
            Feedback unavailable. Refresh to check the recorded decision.
          </p>
        )}
        <details>
          <summary>Recent predictions · {items.length} intervals</summary>
          <div
            className="outlook-scroll"
            role="region"
            tabIndex={0}
            aria-label="Prediction history"
          >
            <table>
              <thead>
                <tr>
                  <th>UTC</th>
                  <th>Version</th>
                  <th>Latency</th>
                  <th>Pressure</th>
                  <th>Opening UTC</th>
                </tr>
              </thead>
              <tbody>
                {items.map((p) => (
                  <tr key={p.at}>
                    <td>{stamp(p.at)}</td>
                    <td>{p.version}</td>
                    {["degradation", "pressure"].map((t) => (
                      <td key={t}>
                        {p.risks[t]?.score != null
                          ? pct(p.risks[t].score)
                          : p.risks[t]
                            ? "Observed"
                            : p.status}
                      </td>
                    ))}
                    <td>
                      {p.risks.pressure?.opened
                        ? stamp(p.risks.pressure.opened)
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
        <div>
          {older && <button onClick={older}>Older intervals</button>}{" "}
          {newest && <button onClick={newest}>Latest intervals</button>}
        </div>
      </div>
    </section>
  );
}

export default function Predictions({
  workspace,
  service,
  run,
  panel,
  interrupted = false,
  notify,
  select,
  monitor,
  incidents,
}: Props) {
  const [before, setBefore] = useState<number>();
  const [page, setPage] = useState(257);
  const models = panel === "models" || panel === "performance";
  const base = "/workspaces/" + workspace.id;
  const prefix = [workspace.id, "commerce", "outlook"];
  const modelQuery = useQuery({
    queryKey: [...prefix, "registry", page],
    enabled: models,
    queryFn: ({ signal }) =>
      incidentRead<Registry>(base, "/models?before=" + page, signal),
  });
  const search = new URLSearchParams({
    service_id: service,
    run_id: run?.id ?? "",
  });
  if (before && panel === "live") search.set("before", String(before));
  const points = useQuery({
    queryKey: [...prefix, "points", search.toString()],
    enabled: !!run,
    refetchInterval: 15000,
    queryFn: ({ signal }) =>
      incidentRead<Outlook>(base, "/predictions?" + search, signal),
  });
  const query = models ? modelQuery : points;
  const info = points.data;
  const latest = info?.items[0];
  const past = !!before && panel === "live";
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!run) return;
    const update = () => setNow(Date.now());
    const timer = window.setInterval(update, 1000);
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, [run]);
  const age =
    info?.age == null
      ? null
      : info.age + Math.max(0, Math.floor((now - points.dataUpdatedAt) / 1000));
  const behind =
    !past && run && latest && latest.at !== run.started + run.step * 5;
  const stale =
    info?.status === "stale" ||
    run?.state !== "running" ||
    (age !== null && age > 30);
  const historical = stale || interrupted || behind;
  const reportShift = useEffectEvent((rows: Notice[]) => notify?.(rows));
  useEffect(() => {
    if (
      !info ||
      !run ||
      !latest ||
      historical ||
      past ||
      info.status === "unavailable"
    )
      return;
    const warnings = info.shifts.filter((s) => s.warning);
    if (warnings.length)
      reportShift(
        warnings.map((s) => ({
          kind: "drift",
          incident: "",
          source: [run.id, service, s.kind, s.name].join("/"),
          reference: service,
          title: s.kind + " · " + title(s.name) + " · observation UTC",
          severity: "warning",
          occurred: latest.at,
        })),
      );
  }, [info, run, latest, historical, past, service]);
  return (
    <div className="outlook">
      <div className="outlook-line">
        <h1>Predictive intelligence</h1>
        <nav aria-label="Prediction views">
          {Object.entries(panels).map(([k, label]) => (
            <button
              key={k}
              onClick={() => {
                select(k);
                setBefore(undefined);
                setPage(257);
              }}
              aria-pressed={panel === k}
            >
              {label}
            </button>
          ))}
        </nav>
      </div>
      {models && points.isError && (
        <p role="alert">
          Live predictions unavailable. Refresh to check the latest receipt.
        </p>
      )}
      {info && run && !points.isError && (
        <>
          <div className="outlook-line">
            <p data-testid="prediction-step">
              {service} · {info.active} ·{" "}
              {run.state === "running" && interrupted
                ? "updates interrupted"
                : run.state}{" "}
              · Step {run.step}{" "}
              {age !== null && "· Latest receipt " + age + " s ago"}
            </p>
            <div>
              <button onClick={monitor}>Simulator controls</button>{" "}
              <button onClick={incidents}>Review incidents</button>
            </div>
          </div>
          {info.status === "unavailable" ? (
            <p role="alert">
              Model unavailable. Check the release in Model registry. Only saved
              history is shown.
            </p>
          ) : stale ? (
            <p role="status">
              Stale forecast · Historical values only. Resume traffic or wait
              for a fresh interval on the active release.
            </p>
          ) : interrupted ? (
            <p role="status">Updates interrupted · Historical values only.</p>
          ) : behind ? (
            <p role="status">
              Checking latest forecast · Historical values only.
            </p>
          ) : null}
        </>
      )}
      {query.isError ? (
        <p role="alert">
          Predictions unavailable. Check the connection and refresh.{" "}
          <button onClick={() => void query.refetch()}>Retry</button>
        </p>
      ) : !models && !run ? (
        <section className="panel outlook-body">
          <h3>No simulator run</h3>
          <p>
            Start burst traffic in Monitoring. Six intervals provide the first
            forecast.
          </p>
          <button onClick={monitor}>Open monitoring</button>
        </section>
      ) : query.isPending ? (
        <p role="status">Reading verified predictions…</p>
      ) : models && modelQuery.data ? (
        <>
          {panel === "models" ? (
            <Models data={modelQuery.data} base={base} changePage={setPage} />
          ) : modelQuery.data.ledger ? (
            <Performance
              ledger={modelQuery.data.ledger}
              active={modelQuery.data.active}
            />
          ) : (
            <p role="alert">
              Model evaluation unavailable. Refresh after restoring the release.
            </p>
          )}
        </>
      ) : (
        info &&
        run && (
          <>
            {info.status === "insufficient" && (
              <p role="status">
                Insufficient evidence · Six consecutive observations required (
                {Math.min(6, info.items.length)} of 6). Keep traffic running in
                this tab.
              </p>
            )}
            {panel === "drift"
              ? info.shifts.length > 0 && <Drift rows={info.shifts} />
              : latest && (
                  <>
                    {past ? (
                      <p>
                        Historical intervals · Forecast times follow the
                        simulator clock.
                      </p>
                    ) : (
                      latest.status === "scored" &&
                      info.status !== "unavailable" && (
                        <div className="outlook-grid">
                          <Forecast items={info.items} service={service} />
                          <section className="panel">
                            <div className="panel-title">
                              <h2>
                                {historical
                                  ? "Historical risk"
                                  : "Failure risk"}
                              </h2>
                              <span>
                                {latest.version} ·{" "}
                                {latest.elapsed_us.toFixed(0)} µs
                              </span>
                            </div>
                            {Object.entries(latest.risks).map(([name, r]) => (
                              <Risk key={name} name={name} estimate={r} />
                            ))}
                            <details>
                              <summary>
                                Supporting telemetry · {stamp(latest.at)} UTC
                              </summary>
                              {metrics
                                .slice(0, latest.observed?.length)
                                .map(([k, label, unit], i) => (
                                  <p key={k}>
                                    {label} · {latest.observed?.[i]?.toFixed(2)}{" "}
                                    {unit}
                                  </p>
                                ))}
                            </details>
                            <small>
                              Scores describe simulator outcomes. A warning does
                              not confirm an incident or trigger action.
                            </small>
                          </section>
                        </div>
                      )
                    )}
                    <History
                      items={info.items}
                      service={service}
                      base={base}
                      run={run.id}
                      canReview={!["viewer", "demo"].includes(workspace.role)}
                      older={
                        info.next_before
                          ? () => setBefore(info.next_before!)
                          : undefined
                      }
                      newest={past ? () => setBefore(undefined) : undefined}
                    />
                  </>
                )}
          </>
        )
      )}
    </div>
  );
}
