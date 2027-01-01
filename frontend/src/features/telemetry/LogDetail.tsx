import { useState } from "react";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { account } from "../../services/identity";
import type { LogRow } from "./data";

type Context = {
  template: string;
  current_count: number;
  previous_count: number;
  span: {
    payload: { operation: string; duration_ms: number; status: string };
  } | null;
  metrics: Record<string, number>;
};

export function LogDetail({
  base,
  row,
  traceHref,
}: {
  base: string;
  row: LogRow;
  traceHref?: string;
}) {
  const [opened, setOpened] = useState(false);
  const query = useQuery({
    queryKey: [base, "log-context", row.event_id],
    enabled: opened,
    queryFn: ({ signal }) =>
      account<Context>(
        base + "/logs/" + row.event_id + "/context",
        "GET",
        undefined,
        signal,
      ),
  });
  const data = query.data;
  return (
    <details onToggle={(e) => setOpened(e.currentTarget.open)}>
      <summary>
        <time>{row.occurred_at.slice(11, 19)}</time>
        <strong className={row.severity === "error" ? "failed" : ""}>
          {row.severity}
        </strong>
        <span>{row.payload.message}</span>
      </summary>
      <dl>
        {Object.entries({
          "Event ID": row.event_id,
          "Trace ID": row.trace_id,
          "Span ID": row.span_id,
          "Correlation ID": row.correlation_id,
          ...row.attributes,
        }).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v ?? "Unavailable"}</dd>
          </div>
        ))}
      </dl>
      {opened &&
        (query.isError ? (
          <p role="alert">Log context unavailable.</p>
        ) : !data ? (
          <p role="status">Reading context…</p>
        ) : (
          <>
            <p>
              Template <code>{data.template}</code> · {data.current_count} in
              the last 60 s · {data.previous_count} in the preceding 60 s
              {data.previous_count === 0 ? " · Unseen in preceding window" : ""}
            </p>
            <p>
              {data.span
                ? data.span.payload.operation +
                  " · " +
                  data.span.payload.duration_ms.toFixed(1) +
                  " ms · " +
                  data.span.payload.status
                : "Linked span unavailable"}
              {data.metrics.latency_mean !== undefined &&
                " · Service mean " +
                  data.metrics.latency_mean.toFixed(1) +
                  " ms (60 s)"}
            </p>
            {data.span && traceHref && (
              <Link to={traceHref}>Inspect distributed trace</Link>
            )}
          </>
        ))}
    </details>
  );
}
