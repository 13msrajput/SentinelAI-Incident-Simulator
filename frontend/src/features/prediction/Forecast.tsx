import { useState } from "react";
import { metrics, stamp, type Point } from "./data";

export function Forecast({
  items,
  service,
}: {
  items: Point[];
  service: string;
}) {
  const [metric, setMetric] = useState(2);
  const [, label, unit] = metrics[metric] ?? metrics[2];
  const latest = items[0];
  if (!latest) return null;
  const past = items
    .slice(0, 12)
    .reverse()
    .map((p) => ({ at: p.at, value: p.observed?.[metric] }));
  const future = Object.entries(latest.forecasts).map(([at, v]) => ({
    at: Number(at),
    value: v[metric],
  }));
  const rows = [...past, ...future];
  const values = rows.flatMap((p) => (p.value === undefined ? [] : [p.value]));
  const bottom = Math.max(0, Math.floor(Math.min(...values) * 0.85));
  const top = Math.max(bottom + 1, Math.ceil(Math.max(...values) * 1.1));
  const start = past[0]!.at;
  const x = (at: number) => 18 + (78 * (at - start)) / (latest.at + 10 - start);
  const y = (v: number) => 10 + (78 * (top - v)) / (top - bottom);
  return (
    <section className="panel outlook-plot" aria-label="Metric forecast">
      <div className="panel-title">
        <h2>Metric forecast</h2>
        <label>
          Metric
          <select value={metric} onChange={(e) => setMetric(+e.target.value)}>
            {metrics
              .slice(0, service === "database" ? 6 : 5)
              .map(([key, text], i) => (
                <option key={key} value={i}>
                  {text}
                </option>
              ))}
          </select>
        </label>
      </div>
      <figure>
        <figcaption>
          <span>
            {label} · {unit}
          </span>
          <span>
            <i />
            Observed
          </span>
          <span>
            <i className="dashed" />
            Forecast
          </span>
        </figcaption>
        <svg
          role="img"
          aria-label={label + " history and two forecast values in " + unit}
          width="100%"
          height="220"
        >
          <rect
            x={x(latest.at) + "%"}
            y="6%"
            width={99 - x(latest.at) + "%"}
            height="85%"
            fill="var(--raised)"
          />
          {[top, (top + bottom) / 2, bottom].map((v) => (
            <g key={v}>
              <line
                x1="18%"
                x2="99%"
                y1={y(v) + "%"}
                y2={y(v) + "%"}
                stroke="var(--border)"
              />
              <text x="1" y={y(v) + "%"} dy="-5">
                {v}
              </text>
            </g>
          ))}
          {rows.map(({ at, value }, i) => {
            if (value === undefined) return null;
            const prev = rows[i - 1];
            const color = at > latest.at ? "var(--warning)" : "var(--accent)";
            return (
              <g key={at}>
                {prev?.value !== undefined && prev.at + 5 === at && (
                  <line
                    x1={x(prev.at) + "%"}
                    x2={x(at) + "%"}
                    y1={y(prev.value) + "%"}
                    y2={y(value) + "%"}
                    strokeWidth="2.5"
                    stroke={color}
                    strokeDasharray={at > latest.at ? "6 4" : undefined}
                  />
                )}
                <circle
                  cx={x(at) + "%"}
                  cy={y(value) + "%"}
                  r={at > latest.at ? 4 : 3}
                  fill={color}
                >
                  <title>
                    {stamp(at)} · {value.toFixed(2)} {unit}
                  </title>
                </circle>
              </g>
            );
          })}
        </svg>
        <div className="outlook-times">
          <span>{stamp(start)} UTC</span>
          <span>{stamp(latest.at + 10)} UTC</span>
        </div>
      </figure>
      <div className="forecast-readings">
        {[past[past.length - 1]!, ...future].map(({ at, value }, i) => (
          <div key={at}>
            <span>
              {i ? "+" + i * 5 + " s" : "Observed"} · {stamp(at)}
            </span>
            <strong>
              {value?.toFixed(2) ?? "—"} {unit}
            </strong>
          </div>
        ))}
      </div>
      <details>
        <summary>View measurements and forecast values</summary>
        <div
          className="outlook-scroll"
          role="region"
          tabIndex={0}
          aria-label="Forecast values"
        >
          <table>
            <thead>
              <tr>
                <th>UTC</th>
                <th>Source</th>
                <th>{unit}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.at}>
                  <td>{stamp(p.at)}</td>
                  <td>{p.at > latest.at ? "Forecast" : "Observed"}</td>
                  <td>{p.value?.toFixed(2) ?? "Missing"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <small>
        Held-out errors are in Model performance. No interval coverage has been
        established.
      </small>
    </section>
  );
}
