import { Link } from "react-router";
import { type Evidence, stamp } from "./data";

export function EvidencePanel({
  evidence,
  revision,
  wid,
  run,
}: {
  evidence: Evidence;
  revision: number;
  wid: string;
  run: string;
}) {
  const g = evidence.group;
  function href(service: string, extra: Record<string, string> = {}) {
    return (
      "/monitor?" +
      new URLSearchParams({
        w: wid,
        environment: "commerce",
        view: "topology",
        service,
        minutes: "15",
        until: String(evidence.end_us),
        group: g?.key ?? "",
        investigationRun: run,
        ...extra,
      })
    );
  }
  const expired = Date.now() - evidence.end_us / 1000 > 7 * 86400000;
  return (
    <section className="panel inc-panel">
      <h3>Investigation evidence</h3>
      <p>
        Snapshot r{revision} · Window ends{" "}
        {stamp(Math.floor(evidence.end_us / 1000000))}
      </p>
      <dl className="inc-facts">
        <div>
          <dt>Detector</dt>
          <dd>{evidence.model_version ?? "Unavailable"}</dd>
        </div>
        <div>
          <dt>Correlation and ranking</dt>
          <dd>{evidence.algorithm}</dd>
        </div>
        <div>
          <dt>Recovery at capture</dt>
          <dd>{evidence.recovery}</dd>
        </div>
      </dl>
      <small>
        Historical snapshot · Last health receipt{" "}
        {stamp(evidence.latest_receipt)}. Resolution checks this run again.
      </small>
      <details>
        <summary>Capture provenance</summary>
        <p>
          Observation window {stamp(evidence.start_us / 1000000)} –{" "}
          {stamp(evidence.end_us / 1000000)}
        </p>
        <p>
          Latest health receipt {stamp(evidence.latest_receipt)} · Feature
          schema {evidence.feature_schema}
        </p>
        <p>Topology revision {evidence.topology_revision ?? "Unavailable"}</p>
        {evidence.healthy_samples?.map((s) => (
          <p key={s.event_id}>
            {s.service} · healthy · {stamp(s.occurred_us / 1000000)} ·{" "}
            <code>{s.event_id}</code>
          </p>
        ))}
      </details>
      {g ? (
        <>
          <p>
            {g.count} anomaly observations · {g.state} · {g.services.length}{" "}
            implicated services
          </p>
          <h4>Candidate origins</h4>
          {g.candidates.map((c, index) => (
            <details key={c.service} open={index === 0}>
              <summary>
                {c.service} · rank {index + 1} · score {c.score.toFixed(3)}
              </summary>
              <p>
                {c.signal.latency_ms.toFixed(1)} ms mean latency ·{" "}
                {c.signal.error_pct.toFixed(1)}% errors · detector score{" "}
                {c.signal.score.toFixed(3)}
              </p>
              {c.missing.length > 0 && <p>{c.missing.join(" · ")}</p>}
              {c.conflict.length > 0 && (
                <p>Also anomalous downstream: {c.conflict.join(", ")}</p>
              )}
              {expired ? (
                <p>Raw evidence retention elapsed.</p>
              ) : (
                <div className="inc-links">
                  <Link to={href(c.service)}>Topology</Link>
                  <Link to={href(c.service, { evidence: c.signal.event_id })}>
                    Metric
                  </Link>
                  {c.signal.log_id && (
                    <Link to={href(c.service, { evidence: c.signal.log_id })}>
                      Log
                    </Link>
                  )}
                  {c.signal.trace && (
                    <Link
                      to={href(c.service, {
                        view: "traces",
                        trace: c.signal.trace,
                        span: evidence.span_ids[c.service] ?? "",
                      })}
                    >
                      Trace
                    </Link>
                  )}
                </div>
              )}
            </details>
          ))}
          <details>
            <summary>Potential impact and observed health</summary>
            {Object.entries(evidence.health).map(([s, h]) => (
              <p key={s}>
                {s} · {h}
                {evidence.potential_paths[s]
                  ? " · " + evidence.potential_paths[s].join(" → ")
                  : ""}
              </p>
            ))}
          </details>
        </>
      ) : (
        <p>Insufficient retained observations for a candidate ranking.</p>
      )}
    </section>
  );
}
