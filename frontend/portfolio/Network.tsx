import { useState } from "react";
import { ArrowRight, Server, Database, Layers } from "lucide-react";
import { type Position, type Span, clock, label, bad } from "./data";
type Inspection = Position & { service: string; select: (s: string) => void };
const nodes: Record<string, [number, number]> = {
  gateway: [12, 50],
  auth: [37, 29],
  cart: [37, 9],
  product: [37, 50],
  checkout: [37, 71],
  user: [37, 91],
  inventory: [63, 47],
  payment: [63, 67],
  notification: [63, 86],
  database: [88, 64],
  cache: [88, 14],
};
function Details({ span, i }: { span: Span; i: number }) {
  return (
    <>
      <header>
        <h2>{span.service}</h2>
        <span className={"tag " + (bad(span) ? "critical" : "good")}>
          {label(span.health)}
        </span>
      </header>
      <dl>
        <dt>Parent span</dt>
        <dd>{span.parent ?? "Root"}</dd>
        <dt>Start offset</dt>
        <dd>+{span.offset} ms</dd>
        <dt>Duration</dt>
        <dd>{span.ms.toFixed(2)} ms</dd>
        <dt>Span result</dt>
        <dd>{span.status}</dd>
      </dl>
      <h3>Correlated log</h3>
      <div className="inset">
        <time>
          {clock(i)}.{String(span.offset).padStart(3, "0")}
        </time>{" "}
        ·{" "}
        <code className={span.level === "error" ? "danger" : ""}>
          {span.level}
        </code>
        <p>{span.log}</p>
      </div>
    </>
  );
}
export function Topology({ run, frame, i, service, select }: Inspection) {
  const selected = frame.trace.find((s) => s.service === service)!;
  const links = run.edges.filter((e) =>
    [e.caller, e.dependency].includes(service),
  );
  const path = run.paths[service];
  return (
    <div className="split">
      <section className="panel">
        <header>
          <h2>Service topology</h2>
          <code>{frame.trace.filter(bad).length} degraded</code>
        </header>
        <p>
          Caller → dependency · {run.edges.length} links at {clock(run.review)}.
          Dashes mark declared links without sampled calls. Health follows the
          cursor.
        </p>
        <div className="map">
          <svg
            viewBox="0 0 1000 500"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <defs>
              {["normal", "selected"].map((k) => (
                <marker
                  key={k}
                  id={k}
                  markerWidth="6"
                  markerHeight="6"
                  refX="5"
                  refY="3"
                  orient="auto"
                >
                  <path
                    d="M0 0L6 3L0 6Z"
                    fill={k === "selected" ? "var(--accent)" : "var(--outline)"}
                  />
                </marker>
              ))}
            </defs>
            {[...run.edges]
              .sort(
                (a, b) => Number(links.includes(a)) - Number(links.includes(b)),
              )
              .map((e) => {
                const [cx, cy] = nodes[e.caller]!,
                  [tx, ty] = nodes[e.dependency]!;
                const x = cx * 10 + 102,
                  y = cy * 5,
                  end = tx * 10 - 104,
                  to = ty * 5,
                  emphasis = links.includes(e);
                const route =
                  tx - cx < 30
                    ? "M" +
                      x +
                      " " +
                      y +
                      " C" +
                      (x + 28) +
                      " " +
                      y +
                      " " +
                      (end - 28) +
                      " " +
                      to +
                      " " +
                      end +
                      " " +
                      to
                    : "M" +
                      x +
                      " " +
                      y +
                      " H500 V" +
                      (e.caller === "user"
                        ? 485
                        : e.dependency === "cache"
                          ? 105
                          : 170) +
                      " H760 V" +
                      to +
                      " H" +
                      end;
                return (
                  <path
                    key={e.caller + e.dependency}
                    d={route}
                    stroke={emphasis ? "var(--accent)" : "var(--outline)"}
                    fill="none"
                    strokeDasharray={e.samples ? undefined : "6 4"}
                    opacity={emphasis ? 1 : 0.5}
                    strokeWidth={emphasis ? 3 : 2}
                    markerEnd={emphasis ? "url(#selected)" : "url(#normal)"}
                  />
                );
              })}
          </svg>
          {frame.trace.map((s) => {
            const [x, y] = nodes[s.service]!,
              Icon =
                s.service === "database"
                  ? Database
                  : s.service === "cache"
                    ? Layers
                    : Server;
            return (
              <button
                className={"node " + (bad(s) ? "fail" : "")}
                key={s.service}
                aria-pressed={service === s.service}
                style={{ left: x + "%", top: y + "%" }}
                onClick={() => select(s.service)}
              >
                <Icon size={16} />
                <span>
                  {s.service}
                  <small>{label(s.health)}</small>
                </span>
              </button>
            );
          })}
        </div>
        <h3>Potential blast radius · {clock(run.review)}</h3>
        <p>
          From {run.service} to {Object.keys(run.paths).length} reachable
          callers. Select a caller to inspect its path. Reachability alone does
          not establish cause.
        </p>
        <div className="chips">
          {Object.keys(run.paths).map((name) => (
            <button
              key={name}
              aria-pressed={service === name}
              onClick={() => select(name)}
            >
              {name}
            </button>
          ))}
        </div>
      </section>
      <section className="panel">
        <Details span={selected} i={i} />
        <h3>Impact path at review</h3>
        <p>
          {path?.join(" → ") ??
            (service === run.service
              ? "Selected origin"
              : "Outside the recorded impact paths")}
        </p>
        <h3>Linked services · samples</h3>
        {links.map((e) => (
          <button
            key={e.caller + e.dependency}
            className="edge"
            onClick={() =>
              select(service === e.caller ? e.dependency : e.caller)
            }
          >
            {e.caller} <ArrowRight size={13} />
            {e.dependency} <code>{e.samples}</code>
          </button>
        ))}
      </section>
    </div>
  );
}
export function Traces({ frame, service, i, select }: Inspection) {
  const [errors, filter] = useState(false);
  const spans = frame.trace,
    limit = Math.max(...spans.map((s) => s.offset + s.ms));
  return (
    <div className="split">
      <section className="panel">
        <header>
          <h2>Trace waterfall</h2>
          <button
            className="chip"
            aria-pressed={errors}
            onClick={() => filter(!errors)}
          >
            Errors only
          </button>
        </header>
        <p>
          One recorded trace · {spans.length} spans · common scale from 0 to{" "}
          {limit.toFixed(2)} ms
        </p>
        <div className="water label">
          <span>Service</span>
          <span>+ms</span>
          <span>Duration</span>
          <span>Result</span>
        </div>
        {spans
          .filter((s) => !errors || s.status === "error")
          .map((s) => (
            <button
              key={s.service}
              className="water"
              aria-pressed={service === s.service}
              onClick={() => select(s.service)}
            >
              <strong>{s.service}</strong>
              <code>{s.offset}</code>
              <span className="track">
                <i
                  className={s.status}
                  style={{
                    width: (s.ms * 100) / limit + "%",
                    left: (s.offset * 100) / limit + "%",
                  }}
                />
              </span>
              <code>{s.ms.toFixed(2)}</code>
              <span className={s.status === "error" ? "danger" : ""}>
                {s.status}
              </span>
            </button>
          ))}
        {errors && !spans.some((s) => s.status === "error") && (
          <p>No span errors at {clock(i)}.</p>
        )}
      </section>
      <section className="panel">
        <Details span={spans.find((s) => s.service === service)!} i={i} />
        <p>
          Span result and service health are separate observations. Selecting a
          span shows the log linked by the original trace and span identifiers.
        </p>
      </section>
    </div>
  );
}
