import { incidentRead } from "../incidents/data";
import { useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { account } from "../../services/identity";
import { clock, label } from "./data";

type Evidence = {
  feature: string;
  unit: string;
  value: number;
  low: number;
  high: number;
};
type Prediction = {
  at: number;
  inferred_at: number;
  event_id: string;
  status: string;
  severity: string | null;
  score: number | null;
  threshold: number | null;
  forest_score: number | null;
  forest_threshold: number | null;
  version: string | null;
  algorithm: string | null;
  elapsed_us: number | null;
  prior_samples: number;
  evidence: Evidence[];
};
type Alert = {
  opened: number;
  last_hit: number;
  recovered: number | null;
  services: string[];
  hits: number;
  feedback: string | null;
};
type Timeline = {
  items: Prediction[];
  groups: Alert[];
  next_before: number | null;
};
type Model = {
  runs: { id: string; started: number }[];
  available: boolean;
  version: string | null;
  algorithm: string | null;
  threshold: number | null;
  forest: string | null;
  evaluation: {
    dataset: string;
    test_f1: number;
    test_recall: number;
    test_fpr: number;
    trained_at: string;
  } | null;
};
const fmt = (n: number | null, d = 2) => (n == null ? "—" : n.toFixed(d));
const names: Record<string, string> = {
  latency_ms: "Mean latency",
  error_pct: "Error rate",
  requests_per_second: "Throughput",
  cpu_pct: "CPU",
  memory_pct: "Memory",
};
const method = (s: string | null) =>
  s === "isolation_forest"
    ? "Isolation Forest"
    : s === "static"
      ? "Static threshold"
      : label(s ?? "unavailable");

export function EvidenceTable({ point }: { point: Prediction }) {
  return (
    <div className="detection-evidence">
      <p>
        {method(point.algorithm)} · {point.version} · {fmt(point.elapsed_us, 0)}{" "}
        µs inference
      </p>
      <p>
        Isolation Forest score {fmt(point.forest_score, 4)} · model threshold{" "}
        {fmt(point.forest_threshold, 4)}
      </p>
      <table>
        <caption>
          Observed values and healthy training ranges (1st–99th percentile)
        </caption>
        <thead>
          <tr>
            <th>Measurement</th>
            <th>Observed</th>
            <th>Expected</th>
          </tr>
        </thead>
        <tbody>
          {point.evidence.map((e) => (
            <tr key={e.feature}>
              <th>{names[e.feature] ?? label(e.feature)}</th>
              <td>
                {fmt(e.value)} {e.unit}
              </td>
              <td>
                {fmt(e.low)}–{fmt(e.high)} {e.unit}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <small>
        {point.prior_samples} prior samples in 60 s · evidence recorded{" "}
        {clock(point.inferred_at)} UTC
      </small>
    </div>
  );
}

function ScoreChart({ items }: { items: Prediction[] }) {
  const series = [...items].reverse(),
    valid = series.filter((x) => x.score != null && x.threshold != null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(580);
  const hasScores = valid.length > 0;
  useLayoutEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const measure = () => setWidth(svg.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(svg);
    return () => observer.disconnect();
  }, [hasScores]);
  if (!hasScores) return <p>No scored observations in this window.</p>;
  const min = Math.min(0, ...valid.map((p) => p.score!)),
    max = Math.max(
      min + 0.01,
      ...valid.flatMap((p) => [p.score!, p.threshold!]),
    );
  const start = series[0]!.at,
    end = series[series.length - 1]!.at;
  const x = (t: number) =>
      42 + ((t - start) / Math.max(end - start, 5)) * Math.max(0, width - 50),
    y = (score: number) => 92 - (82 * (score - min)) / (max - min);
  const line = series
    .map((p, i) =>
      p.score === null
        ? ""
        : (i === 0 || series[i - 1]!.score === null ? "M" : "L") +
          x(p.at) +
          " " +
          y(p.score),
    )
    .join(" ");
  return (
    <figure className="score-chart">
      <figcaption>
        Detection score <span>◆ Anomaly · dashed line is the threshold</span>
      </figcaption>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${Math.max(width, 1)} 104`}
        role="img"
        aria-label={
          "Detection score by simulation time, threshold " +
          fmt(valid[0]!.threshold, 3)
        }
      >
        <text x="0" y="15" fill="currentColor" fontSize="12">
          {fmt(max)}
        </text>
        <text x="0" y="95" fill="currentColor" fontSize="12">
          {fmt(min)}
        </text>
        <line
          x1="42"
          x2={width - 8}
          y1={y(valid[0]!.threshold!)}
          y2={y(valid[0]!.threshold!)}
          stroke="currentColor"
          strokeDasharray="5 4"
        />
        <path d={line} fill="none" stroke="var(--accent)" strokeWidth="2.5" />
        {valid.map((p) => (
          <g key={p.at}>
            <title>
              {clock(p.at)} UTC · {p.severity} · {fmt(p.score, 3)}
            </title>
            {p.severity === "normal" ? (
              <circle
                cx={x(p.at)}
                cy={y(p.score!)}
                r="3"
                fill="var(--accent)"
              />
            ) : (
              <rect
                x={x(p.at) - 4}
                y={y(p.score!) - 4}
                width="8"
                height="8"
                transform={"rotate(45 " + x(p.at) + " " + y(p.score!) + ")"}
                fill="currentColor"
              />
            )}
          </g>
        ))}
      </svg>
      <div className="trend-times">
        <span>{clock(start)} UTC</span>
        <span>{clock(end)} UTC</span>
      </div>
    </figure>
  );
}

export function useDetector(wid: string, run?: string, enabled = true) {
  return useQuery({
    queryKey: [wid, "model", run],
    staleTime: 15000,
    gcTime: 30000,
    enabled,
    queryFn: ({ signal }) =>
      incidentRead<Model>(
        "/workspaces/" + wid + "/detection",
        "/model",
        signal,
      ),
  });
}

export function Detection({
  wid,
  run,
  service,
  minutes,
  canReview,
}: {
  wid: string;
  run?: string;
  service: string;
  minutes: string;
  canReview: boolean;
}) {
  const base = "/workspaces/" + wid + "/detection",
    key = [wid, "commerce", "detection"];
  const cache = useQueryClient();
  const [before, setBefore] = useState<number | null>(null);
  const [archived, setArchived] = useState("");
  const selectedRun = archived || run;
  const info = useDetector(wid, run);
  const params = new URLSearchParams({
    run_id: selectedRun ?? "",
    service_id: service,
    minutes,
  });
  if (before !== null) params.set("before", String(before));
  const series = useQuery({
    queryKey: [...key, params.toString()],
    enabled: !!selectedRun,
    queryFn: ({ signal }) =>
      incidentRead<Timeline>(base, "/timeline?" + params, signal),
  });
  const vote = useMutation({
    mutationFn: ({ opened, verdict }: { opened: number; verdict: string }) =>
      account(
        base + "/runs/" + selectedRun + "/groups/" + opened + "/feedback",
        "POST",
        { verdict },
      ),
    onSuccess: () => cache.invalidateQueries({ queryKey: key }),
  });
  const data = series.data;
  return (
    <section className="panel detection-panel" aria-label="Anomaly detection">
      <div className="panel-title">
        <h2>Anomaly detection</h2>
        <code>{service}</code>
      </div>
      <div className="detection-body">
        {selectedRun && (
          <p>
            Run history · last {minutes} min of simulation time. Scores, alerts
            and evidence remain available after traffic stops, within retention
            limits.
          </p>
        )}
        {info.data && info.data.runs.length > 1 && (
          <label>
            Detection history
            <select
              value={archived}
              onChange={(e) => {
                setArchived(e.target.value);
                setBefore(null);
              }}
            >
              <option value="">Current simulation</option>
              {info.data.runs
                .filter((r) => r.id !== run)
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {new Date(r.started * 1000)
                      .toISOString()
                      .replace("T", " ")
                      .slice(0, 19)}{" "}
                    UTC · {r.id.slice(0, 8)}
                  </option>
                ))}
            </select>
          </label>
        )}
        {info.isPending ? (
          <p role="status">Loading detector…</p>
        ) : info.isError ? (
          <p>Model status unavailable. Refresh to retry.</p>
        ) : !info.data.available ? (
          <p>Detector unavailable. Check the verified local artifact.</p>
        ) : (
          <>
            <p>
              <strong>{method(info.data.algorithm)}</strong> · threshold{" "}
              {fmt(info.data.threshold, 3)}
            </p>
            <details>
              <summary>Model and held-out evaluation</summary>
              <p>
                {info.data.version} · {info.data.evaluation?.dataset} ·{" "}
                {info.data.forest}
              </p>
              <p>
                Simulated held-out F1{" "}
                {fmt(info.data.evaluation?.test_f1 ?? null, 3)} · recall{" "}
                {fmt(info.data.evaluation?.test_recall ?? null, 3)} ·
                false-positive rate{" "}
                {fmt(
                  info.data.evaluation
                    ? info.data.evaluation.test_fpr * 100
                    : null,
                  2,
                )}
                %
              </p>
            </details>
          </>
        )}
        {!run ? (
          <p>Start traffic to collect detection evidence.</p>
        ) : series.isPending ? (
          <p role="status">Loading detection evidence…</p>
        ) : series.isError ? (
          <p>Detection evidence unavailable. Refresh to retry.</p>
        ) : (
          data && (
            <>
              {data.items.length === 0 ? (
                <p>No scored intervals in this window.</p>
              ) : (
                <ScoreChart items={data.items} />
              )}
              <h3>Run alerts</h3>
              {data.groups.length === 0 ? (
                <p>No grouped alerts in this window.</p>
              ) : (
                data.groups.map((g) => (
                  <div key={g.opened} className="detection-alert">
                    <strong>
                      {g.recovered === null ? "Open alert" : "Recovered alert"}{" "}
                      · {clock(g.opened)} UTC
                    </strong>
                    <p>
                      {g.hits} flagged observations · {g.services.join(", ")}
                      {g.recovered !== null
                        ? " · recovered " + clock(g.recovered) + " UTC"
                        : ""}
                    </p>
                    {canReview && (
                      <div className="sim-actions">
                        {["useful", "false_alarm"].map((v) => (
                          <button
                            key={v}
                            disabled={vote.isPending}
                            aria-pressed={g.feedback === v}
                            onClick={() =>
                              vote.mutate({ opened: g.opened, verdict: v })
                            }
                          >
                            {label(v)}
                          </button>
                        ))}
                      </div>
                    )}
                    <Link
                      to={
                        "/monitor?" +
                        new URLSearchParams({
                          w: wid,
                          view: "topology",
                          service,
                          minutes,
                          investigationRun: selectedRun ?? "",
                          until: String((g.last_hit + 1) * 1e6),
                        })
                      }
                    >
                      Investigate this alert
                    </Link>
                  </div>
                ))
              )}
              {vote.isError && <p>Feedback could not be saved.</p>}
              <h3>Observation evidence</h3>
              <div className="evidence-list">
                {data.items.map((p) => (
                  <details key={p.event_id}>
                    <summary>
                      {clock(p.at)} UTC · {p.severity ?? p.status} · score{" "}
                      {fmt(p.score, 3)}
                    </summary>
                    {p.status === "scored" ? (
                      <EvidenceTable point={p} />
                    ) : (
                      <p>
                        {p.status === "missing"
                          ? "Required measurements missing"
                          : "Model unavailable at observation time"}
                      </p>
                    )}
                    <Link
                      to={
                        "/monitor?" +
                        new URLSearchParams({
                          w: wid,
                          view: "topology",
                          service,
                          minutes,
                          investigationRun: selectedRun ?? "",
                          until: String((p.at + 1) * 1e6),
                          evidence: p.event_id,
                        })
                      }
                    >
                      Inspect source and topology
                    </Link>
                  </details>
                ))}
              </div>
              {data.next_before !== null && (
                <button onClick={() => setBefore(data.next_before)}>
                  Older observations
                </button>
              )}
              {before !== null && (
                <button onClick={() => setBefore(null)}>
                  Latest observations
                </button>
              )}
            </>
          )
        )}
      </div>
    </section>
  );
}
