import { useState } from "react";
import { type Trace, ms, utc } from "./data";
export function Waterfall({
  trace,
  openEvidence,
  spanId,
}: {
  trace: Trace;
  openEvidence: (id: string) => void;
  spanId?: string;
}) {
  const [selected, select] = useState(
      trace.spans.find((s) => s.id === spanId)?.id ?? trace.spans[0]?.id ?? "",
    ),
    [collapsed, collapse] = useState<Set<string>>(new Set()),
    [zoom, setZoom] = useState(1);
  const [criticalOnly, focusPath] = useState(false);
  const current = trace.spans.find((s) => s.id === selected);
  const byId = new Map(trace.spans.map((s) => [s.id, s]));
  function visible(parent: string | null) {
    const seen = new Set<string>();
    while (parent && !seen.has(parent)) {
      if (collapsed.has(parent)) return false;
      seen.add(parent);
      parent = byId.get(parent)?.parent ?? null;
    }
    return true;
  }
  const duration = Math.max(1, trace.duration_us);
  return (
    <section className="panel waterfall" aria-label="Trace waterfall">
      <div className="panel-title">
        <h2 tabIndex={-1} id="waterfall-heading">
          Trace waterfall
        </h2>
        <strong>{ms(trace.duration_us)}</strong>
      </div>
      <p>
        <code>{trace.trace_id}</code> · {trace.spans.length} spans ·{" "}
        {trace.state} · {trace.spans.filter((s) => s.status === "error").length}{" "}
        errors
      </p>
      {trace.issues.length > 0 && (
        <p role="status">
          {trace.issues.join(" · ")}. Critical path unavailable.
        </p>
      )}
      <div className="inv-tools">
        <span>Elapsed time from {utc(trace.start_us)}</span>
        {trace.spans.some((s) => s.contribution_us) && (
          <button
            aria-pressed={criticalOnly}
            onClick={() => focusPath((v) => !v)}
          >
            Highlight critical path
          </button>
        )}
        <button onClick={() => setZoom((z) => (z === 1 ? 2 : 1))}>
          {zoom === 1 ? "Zoom timeline" : "Fit timeline"}
        </button>
      </div>
      <div
        className="inv-table"
        tabIndex={0}
        aria-label="Scrollable span timeline"
      >
        <table style={{ width: zoom * 100 + "%" }}>
          <thead>
            <tr>
              <th>Service / operation</th>
              <th className="axis">
                <span>0 ms</span>
                <span>{ms(duration / 2)}</span>
                <span>{ms(duration)}</span>
              </th>
              <th>Duration</th>
            </tr>
          </thead>
          <tbody>
            {trace.spans
              .filter((s) => visible(s.parent))
              .map((s) => (
                <tr
                  data-contributes={
                    criticalOnly ? !!s.contribution_us : undefined
                  }
                  key={s.event_id}
                  className={s.id === selected ? "selected-row" : ""}
                >
                  <td style={{ paddingLeft: 8 + Math.min(8, s.depth) * 12 }}>
                    <span className="sr-only">
                      Level {s.depth + 1} · {s.service} ·{" "}
                      {ms(s.start_us - trace.start_us)} offset
                    </span>
                    {trace.spans.some((c) => c.parent === s.id) && (
                      <button
                        aria-label={"Toggle children of " + s.operation}
                        aria-expanded={!collapsed.has(s.id)}
                        onClick={() =>
                          collapse((prev) => {
                            const next = new Set(prev);
                            if (next.has(s.id)) next.delete(s.id);
                            else next.add(s.id);
                            return next;
                          })
                        }
                      >
                        {collapsed.has(s.id) ? "▸" : "▾"}
                      </button>
                    )}
                    <button
                      aria-pressed={selected === s.id}
                      onClick={() => select(s.id)}
                    >
                      {s.operation}
                    </button>
                  </td>
                  <td>
                    <div className="span-track">
                      <span
                        className={
                          (s.status === "error" ? "error " : "") +
                          (s.contribution_us ? "critical" : "")
                        }
                        style={{
                          left:
                            (100 * (s.start_us - trace.start_us)) / duration +
                            "%",
                          width: (100 * s.duration_us) / duration + "%",
                        }}
                      />
                    </div>
                  </td>
                  <td>
                    {ms(s.duration_us)} ·{" "}
                    <span className={s.status === "error" ? "failed" : ""}>
                      {s.status}
                    </span>
                    {criticalOnly && !!s.contribution_us && (
                      <small> · {ms(s.contribution_us)} contribution</small>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      <p>
        Underlined spans contribute to the synchronous timing estimate.
        Overlapping calls share elapsed time. Async waits are unknown.
      </p>
      {current && (
        <div className="span-detail">
          <h3>{current.operation}</h3>
          <dl>
            <dt>Service / status</dt>
            <dd>
              {current.service} · {current.status}
            </dd>
            <dt>Start offset / inclusive</dt>
            <dd>
              {ms(current.start_us - trace.start_us)} /{" "}
              {ms(current.duration_us)}
            </dd>
            <dt>Self / estimated contribution</dt>
            <dd>
              {current.self_us == null ? "Unavailable" : ms(current.self_us)} /{" "}
              {current.contribution_us == null
                ? "Unavailable"
                : ms(current.contribution_us)}
            </dd>
            <dt>Span / parent</dt>
            <dd>
              {current.id} / {current.parent ?? "Root"}
            </dd>
            <dt>Correlation ID</dt>
            <dd>{current.correlation ?? "Unavailable"}</dd>
            {Object.entries(current.attributes).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <h4>Associated logs</h4>
          {trace.logs
            .filter((l) => l.span_id === selected)
            .map((l) => (
              <button key={l.event_id} onClick={() => openEvidence(l.event_id)}>
                {l.payload.message}
              </button>
            ))}
          {!trace.logs.some((l) => l.span_id === selected) && (
            <p>No retained log for this span.</p>
          )}
          {trace.log_limit_reached && <small>Showing the first 40 logs.</small>}
        </div>
      )}
      {trace.anomalies.length > 0 && (
        <details>
          <summary>
            Related anomalous measurements ({trace.anomalies.length})
          </summary>
          {trace.anomalies.map((id) => (
            <button key={id} onClick={() => openEvidence(id)}>
              {id}
            </button>
          ))}
        </details>
      )}
    </section>
  );
}
