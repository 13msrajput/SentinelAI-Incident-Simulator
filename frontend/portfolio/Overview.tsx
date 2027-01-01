import { useState } from "react";
import {
  ArrowRight,
  Clock3,
  Activity,
  TriangleAlert,
  Gauge,
  ChevronRight,
  Network,
} from "lucide-react";
import {
  type Metric,
  type Position,
  metrics,
  bad,
  clock,
  reading,
  title,
  unit,
  value,
  phase,
  label,
} from "./data";
const icons = [Clock3, Gauge, Activity, TriangleAlert];

function Profile({ run, i, frame, seek, m }: { m: Metric } & Position) {
  const [over, setOver] = useState<number>();
  const focus = over ?? i,
    values = run.samples.map((s) => reading(s, m));
  const max =
    m === "latency"
      ? Math.ceil(Math.max(...values) / 50) * 50
      : m === "score"
        ? 1
        : 100;
  const x = (n: number) => (n * 1000) / (values.length - 1);
  const y = (v: number) => 194 - (180 * v) / max;
  const line = values.map((v, j) => [x(j), y(v)].join(",")).join(" ");
  const point = (n: number) =>
    run.samples[n]!.score >= run.samples[n]!.threshold
      ? "var(--fault)"
      : "var(--plot)";
  const markers = [0, 4, 8, 12, 16, 20, 23];
  return (
    <section className="panel profile">
      <header>
        <h2>{title(run, m)}</h2>
        <code>{run.service}</code>
      </header>
      <div className="legend">
        <span>
          <i />
          Recorded {unit(m) && "(" + unit(m) + ")"}
        </span>
        <span className="hot">
          <i />
          Above anomaly threshold
        </span>
      </div>
      <div className="chart">
        <div className="yAxis">
          {[4, 3, 2, 1, 0].map((n) => (
            <span key={n}>{+((max * n) / 4).toFixed(2)}</span>
          ))}
        </div>
        <div className="plot">
          <svg
            viewBox="0 0 1000 206"
            preserveAspectRatio="none"
            role="img"
            aria-label={
              title(run, m) +
              " from " +
              clock(0) +
              " to " +
              clock(23) +
              ". Selected " +
              clock(i) +
              ", " +
              value(frame, m) +
              " " +
              unit(m)
            }
          >
            <defs>
              <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                <stop stopColor="var(--plot)" stopOpacity=".24" />
                <stop offset="1" stopColor="var(--plot)" stopOpacity=".025" />
              </linearGradient>
              <clipPath id="fault">
                <rect
                  x={x(run.onset - 0.5)}
                  width={x(run.review - run.onset + 1)}
                  height="206"
                />
              </clipPath>
            </defs>
            {[0, 1, 2, 3, 4].map((n) => (
              <line
                key={n}
                x2="1000"
                y1={y((max * n) / 4)}
                y2={y((max * n) / 4)}
                stroke="var(--border)"
                strokeDasharray="5 4"
              />
            ))}
            <rect
              x={x(run.onset - 0.5)}
              width={x(run.review - run.onset + 1)}
              height="194"
              fill="var(--fault)"
              opacity=".075"
            />
            <polygon points={"0,194 " + line + " 1000,194"} fill="url(#area)" />
            {m === "score" && (
              <line
                x2="1000"
                y1={y(frame.threshold)}
                y2={y(frame.threshold)}
                stroke="var(--critical)"
                strokeDasharray="8 6"
              />
            )}
            {["plot", "fault"].map((color) => (
              <polyline
                key={color}
                points={line}
                stroke={"var(--" + color + ")"}
                clipPath={color === "fault" ? "url(#fault)" : undefined}
                fill="none"
                strokeWidth="2.6"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            <line
              x1={x(i)}
              x2={x(i)}
              y2="194"
              stroke="var(--secondary)"
              strokeDasharray="4 3"
            />
          </svg>
          <div aria-hidden="true" className="pins">
            {values.map((v, n) => (
              <span
                key={n}
                className={n === focus ? "point active" : "point"}
                style={{
                  left: x(n) / 10 + "%",
                  top: y(v) / 2.06 + "%",
                  color: point(n),
                }}
              />
            ))}
          </div>
          <div
            className="at"
            style={{
              left: Math.max(12, Math.min(88, x(focus) / 10)) + "%",
              top: y(values[focus]!) > 91 ? "9%" : "70%",
            }}
          >
            <time>{clock(focus)}</time>{" "}
            <strong>
              {value(run.samples[focus]!, m)} {unit(m)}
            </strong>
          </div>
          <div className="ticks">
            {markers.map((n) => (
              <time key={n} style={{ left: x(n) / 10 + "%" }}>
                {clock(n)}
              </time>
            ))}
          </div>
          <input
            type="range"
            min="0"
            max={values.length - 1}
            value={i}
            aria-label={"Inspect " + title(run, m)}
            aria-valuetext={clock(i) + " " + value(frame, m) + unit(m)}
            onPointerMove={(e) => {
              if (e.pointerType === "mouse") {
                const b = e.currentTarget.getBoundingClientRect();
                setOver(
                  Math.min(
                    23,
                    Math.max(
                      0,
                      Math.round((23 * (e.clientX - b.left)) / b.width),
                    ),
                  ),
                );
              }
            }}
            onPointerLeave={() => setOver(undefined)}
            onChange={(e) => seek(+e.target.value)}
            onKeyDown={() => setOver(undefined)}
          />
        </div>
      </div>
      <footer>
        <span>
          Anomaly threshold <code>{frame.threshold.toFixed(3)}</code>
        </span>
        <span>
          {frame.errors} of {frame.requests} requests failed
        </span>
      </footer>
    </section>
  );
}

export function Overview({
  p,
  open,
}: {
  p: Position;
  open: (view: string, service?: string) => void;
}) {
  const [metric, choose] = useState<Metric>("latency");
  const { frame, run, i, seek } = p;
  const affected = frame.trace.filter(bad);
  const status = run.transitions.filter((t) => t.step <= i).at(-1);
  return (
    <>
      <div className="metricGrid">
        {metrics.map((m, index) => {
          const Icon = icons[index]!;
          const values = run.samples.map((s) => reading(s, m));
          const y = (v: number) => 29 - (v / Math.max(...values)) * 24;
          return (
            <button
              className="panel metric"
              key={m}
              aria-pressed={metric === m}
              onClick={() => choose(m)}
            >
              <span className="row">
                <Icon size={16} />
                {title(run, m)}
              </span>
              <span className="reading">
                <b>
                  {value(frame, m)} <small>{unit(m)}</small>
                </b>
                <svg aria-hidden="true" viewBox="0 0 94 34">
                  <polyline
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinejoin="round"
                    points={values
                      .map((v, j) => [j * 3.8 + 3, y(v)].join(","))
                      .join(" ")}
                  />
                  <circle
                    cx={i * 3.8 + 3}
                    cy={y(values[i]!)}
                    r="3.3"
                    fill={
                      i >= run.onset && i <= run.review
                        ? "var(--fault)"
                        : "currentColor"
                    }
                    stroke="var(--surface)"
                  />
                </svg>
              </span>
            </button>
          );
        })}
      </div>
      <div className="split">
        <Profile {...p} m={metric} />
        <section className="panel inspector">
          <header>
            <h2>Incident</h2>
            <span className={"tag " + (affected.length ? "critical" : "good")}>
              {status ? label(status.state) : "No incident"}
            </span>
          </header>
          <div className="row">
            <Network size={16} />
            <strong>
              {affected.length} of {frame.trace.length}
            </strong>{" "}
            services degraded
          </div>
          {i >= run.onset ? (
            <>
              <h3>Ranked origins · {clock(run.review)} snapshot</h3>
              {run.ranking.slice(0, 3).map((r, n) => (
                <button
                  key={r.service}
                  className="rank"
                  onClick={() => open("Topology", r.service)}
                >
                  <span>{n + 1}</span>
                  <span>{r.service}</span>
                  <span className="meter">
                    <i
                      style={{
                        width: (r.score / run.ranking[0]!.score) * 100 + "%",
                      }}
                    />
                  </span>
                  <code>{r.score.toFixed(2)}</code>
                </button>
              ))}
              <button className="link" onClick={() => open("Investigation")}>
                Inspect investigation <ArrowRight size={16} />
              </button>
            </>
          ) : (
            <>
              <p>
                Baseline traffic before the first incident. Compare the
                measurement with fault onset.
              </p>
              <button className="link" onClick={() => seek(run.onset)}>
                Jump to fault <ArrowRight size={16} />
              </button>
            </>
          )}
        </section>
      </div>
      <section className="panel">
        <header>
          <h2>Correlated logs</h2>
          <button className="link" onClick={() => open("Traces")}>
            Trace waterfall <ArrowRight size={16} />
          </button>
        </header>
        {[...frame.trace]
          .sort(
            (a, b) =>
              Number(b.service === run.service) -
                Number(a.service === run.service) ||
              Number(bad(b)) - Number(bad(a)),
          )
          .slice(0, 4)
          .map((s) => (
            <button
              className="logRow"
              key={s.service}
              onClick={() => open("Traces", s.service)}
            >
              <time>
                {clock(i)}.{String(s.offset).padStart(3, "0")}
              </time>
              <code className={s.level === "error" ? "danger" : ""}>
                {s.level}
              </code>
              <strong>{s.service}</strong>
              <span>{s.log}</span>
              <ChevronRight size={16} />
            </button>
          ))}
      </section>
      <div className="row muted">
        Selected interval · {phase(run, i)} · {label(frame.severity)} detector
        reading
      </div>
    </>
  );
}
