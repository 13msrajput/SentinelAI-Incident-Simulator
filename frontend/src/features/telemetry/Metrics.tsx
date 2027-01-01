import { memo, useState, useLayoutEffect, useRef } from "react";
import { clock, reading, signals, type Overview } from "./data";

export const Metrics = memo(function Metrics({
  data,
  service,
}: {
  data: Overview;
  service: string;
}) {
  const [signal, setSignal] = useState("latency_mean");
  const points = data.items.filter((p) => p.service_id === service);
  const latest = points.at(-1);
  const metric = signals.find((s) => s.id === signal)!;
  const values = points.flatMap((p) => {
    const value = reading(p, signal);
    return value !== undefined ? [{ at: p.at, value }] : [];
  });
  const max = Math.max(1, ...values.map((v) => v.value));
  const start = points[0]?.at ?? 0,
    end = latest?.at ?? 0;
  const plot = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(640);
  const sampled = values.length > 0;
  useLayoutEffect(() => {
    const node = plot.current;
    if (!node) return;
    const measure = () => setWidth(Math.max(1, node.clientWidth));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [sampled]);
  const x = (at: number) =>
    8 + ((at - start) / Math.max(1, end - start)) * (width - 16);
  const y = (value: number) => 144 - (136 * value) / max;
  return (
    <section className="panel monitor-metrics">
      <div className="panel-title">
        <h2>Service metrics</h2>
        <code>{service}</code>
      </div>
      <div className="signal-grid">
        {signals
          .filter((s) => s.id !== "pool_utilization" || service === "database")
          .map((s) => {
            const value = latest && reading(latest, s.id);
            return (
              <button
                key={s.id}
                aria-pressed={signal === s.id}
                onClick={() => setSignal(s.id)}
              >
                <span>{s.label}</span>
                <strong>
                  {value === undefined ? "—" : value.toFixed(1)}{" "}
                  <small>{s.unit}</small>
                </strong>
              </button>
            );
          })}
      </div>
      <div className="trend">
        <h3>
          {metric.label} <small>({metric.unit})</small>
        </h3>
        {values.length ? (
          <>
            <div className="trend-axis">
              <small>{max.toFixed(1)}</small>
              <svg
                ref={plot}
                viewBox={"0 0 " + width + " 152"}
                preserveAspectRatio="none"
                role="img"
                aria-label={metric.label + " over virtual or observed UTC time"}
              >
                {[8, 76, 144].map((h) => (
                  <line
                    key={h}
                    x1="0"
                    x2={width}
                    y1={h}
                    y2={h}
                    stroke="var(--border)"
                  />
                ))}
                {values.map((p, i) => (
                  <g key={p.at}>
                    {i > 0 &&
                      p.at - values[i - 1]!.at <= data.bucket_seconds && (
                        <line
                          x1={x(values[i - 1]!.at)}
                          y1={y(values[i - 1]!.value)}
                          x2={x(p.at)}
                          y2={y(p.value)}
                          stroke="var(--accent)"
                          strokeWidth="2"
                        />
                      )}
                    <circle
                      cx={x(p.at)}
                      cy={y(p.value)}
                      r="3"
                      fill="var(--accent)"
                    >
                      <title>
                        {clock(p.at)} UTC · {p.value.toFixed(2)} {metric.unit}
                      </title>
                    </circle>
                  </g>
                ))}
              </svg>
              <small>{(max / 2).toFixed(1)}</small>
              <small>0</small>
            </div>
            <div className="trend-times">
              <time>{clock(start)} UTC</time>
              <time>{clock(end)} UTC</time>
            </div>
            <details>
              <summary>
                {service} · {data.bucket_seconds} s buckets · Show values
              </summary>
              <div
                className="monitor-scroll"
                tabIndex={0}
                role="region"
                aria-label="Measurement values"
              >
                <table>
                  <thead>
                    <tr>
                      <th>UTC</th>
                      <th>
                        {metric.label} ({metric.unit})
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {values.map((p) => (
                      <tr key={p.at}>
                        <td>{clock(p.at)}</td>
                        <td>{p.value.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        ) : (
          <p>No samples for this measurement in the selected window.</p>
        )}
      </div>
    </section>
  );
});
