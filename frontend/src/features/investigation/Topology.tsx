import { useEffect, useRef, useState } from "react";
import { Database, Boxes, Layers, Network } from "lucide-react";
import { type Graph, type Impact, type Node, ms, utc } from "./data";

const tiers = [
  ["gateway"],
  ["auth", "user", "checkout", "product", "cart"],
  ["payment", "notification", "inventory"],
  ["database", "cache"],
];
function position(service: string, nodes: Node[]) {
  const col = tiers.findIndex((t) => t.includes(service));
  if (col < 0)
    return {
      x: 110 + nodes.findIndex((n) => n.service === service) * 230,
      y: 155,
    };
  const tier = tiers[col]!;
  return {
    x: 95 + col * 220,
    y: 48 + (tier.indexOf(service) + 0.5) * (450 / tier.length),
  };
}
export function Topology({
  graph,
  selected,
  choose,
  impact,
  leader,
}: {
  graph: Graph;
  selected: string;
  choose: (s: string) => void;
  impact?: Impact;
  leader?: string;
}) {
  const [zoom, setZoom] = useState(1),
    [find, setFind] = useState(""),
    [kind, setKind] = useState("");
  const container = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState({ x: 0, y: 0, w: 865, h: 520 });
  useEffect(() => {
    const el = container.current;
    if (!el) return;
    const sync = () =>
      setViewport({
        x: (865 * el.scrollLeft) / el.scrollWidth,
        y: (520 * el.scrollTop) / el.scrollHeight,
        w: (865 * el.clientWidth) / el.scrollWidth,
        h: (520 * el.clientHeight) / el.scrollHeight,
      });
    const observer = new ResizeObserver(sync);
    observer.observe(el);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    el.addEventListener("scroll", sync, { passive: true });
    sync();
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", sync);
    };
  }, []);
  const matches = graph.nodes.filter(
    (n) => n.service.includes(find.toLowerCase()) && (!kind || n.kind === kind),
  );
  const visible = new Set(matches.map((n) => n.service));
  const highlighted = new Set(
    Object.values(impact?.paths ?? {}).flatMap((p) =>
      p.slice(1).map((s, i) => s + "/" + p[i]),
    ),
  );
  function fit() {
    setZoom(1);
    container.current?.scrollTo(0, 0);
  }
  return (
    <section className="panel graph-panel" aria-label="Dependency topology">
      <div className="panel-title">
        <h2>Dependency topology</h2>
        <small>
          {graph.nodes.length} components · {graph.edges.length} dependencies
        </small>
      </div>
      <div className="inv-tools">
        <label>
          Find component
          <input
            value={find}
            onChange={(e) => setFind(e.target.value)}
            placeholder="Service name"
          />
        </label>
        <label>
          Component type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All types</option>
            {[...new Set(graph.nodes.map((n) => n.kind))].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <button
          onClick={() => setZoom((z) => Math.min(3, z + 0.25))}
          disabled={zoom >= 3}
          aria-label="Zoom in"
        >
          +
        </button>
        <button
          onClick={() => setZoom((z) => Math.max(0.75, z - 0.25))}
          disabled={zoom <= 0.75}
          aria-label="Zoom out"
        >
          −
        </button>
        <output aria-label="Graph zoom">{Math.round(zoom * 100)}%</output>
        <button onClick={fit}>Fit view</button>
        <button
          onClick={() => {
            fit();
            setFind("");
            setKind("");
          }}
        >
          Reset view
        </button>
      </div>
      <div className="node-picker">
        <label>
          Inspect component
          <select
            value={visible.has(selected) ? selected : ""}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="" disabled>
              Select a component
            </option>
            {matches.map((n) => (
              <option key={n.service} value={n.service}>
                {n.service} · {n.state}
                {leader === n.service ? " · leading hypothesis" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div
        ref={container}
        className="graph-scroll"
        tabIndex={0}
        aria-label="Scrollable dependency graph"
      >
        <svg
          viewBox="0 0 865 520"
          style={{
            width: `calc(min(100cqw, 100cqh * 865 / 520) * ${zoom})`,
          }}
          aria-label="Caller to dependency graph"
        >
          <defs>
            <marker
              id="dep-arrow"
              markerWidth="7"
              markerHeight="7"
              refX="6"
              refY="3.5"
              orient="auto"
            >
              <path d="M0 0 L7 3.5 L0 7" fill="context-stroke" />
            </marker>
          </defs>
          {graph.edges.map((e) => {
            const a = position(e.caller, graph.nodes),
              b = position(e.dependency, graph.nodes),
              right = b.x >= a.x ? 1 : -1;
            const ax = a.x + right * 72,
              bx = b.x - right * 75;
            return (
              <path
                key={e.caller + "/" + e.dependency}
                d={`M${ax} ${a.y} C${ax + right * 52} ${a.y},${bx - right * 52} ${b.y},${bx} ${b.y}`}
                fill="none"
                className={
                  "dep-edge " +
                  (highlighted.has(e.caller + "/" + e.dependency)
                    ? "impact"
                    : "")
                }
                opacity={
                  visible.has(e.caller) && visible.has(e.dependency) ? 1 : 0.12
                }
                strokeDasharray={e.samples ? undefined : "5 5"}
                markerEnd="url(#dep-arrow)"
              >
                <title>
                  {e.caller} calls {e.dependency} · {e.samples} sampled calls
                </title>
              </path>
            );
          })}
          {graph.nodes.map((n) => {
            const { x, y } = position(n.service, graph.nodes);
            const Icon =
              n.kind === "database"
                ? Database
                : n.kind === "cache"
                  ? Layers
                  : n.kind === "gateway"
                    ? Network
                    : Boxes;
            return (
              <g
                key={n.service}
                transform={`translate(${x - 72} ${y - 25})`}
                role="button"
                tabIndex={visible.has(n.service) ? 0 : -1}
                aria-label={"Inspect " + n.service}
                aria-pressed={selected === n.service}
                onClick={() => choose(n.service)}
                onKeyDown={(e) => {
                  if (["Enter", " "].includes(e.key)) {
                    e.preventDefault();
                    choose(n.service);
                  }
                }}
                opacity={visible.has(n.service) ? 1 : 0.22}
                className={
                  "dep-node " +
                  (selected === n.service ? "selected " : "") +
                  (leader === n.service ? "candidate" : "")
                }
              >
                <rect width="144" height="50" rx="5" />
                <Icon x={9} y={9} width={16} height={16} />
                <text x="32" y="22">
                  {n.service}
                </text>
                <text x="32" y="39" className={"node-state " + n.state}>
                  {leader === n.service ? "◆ " : ""}
                  {n.state}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="graph-navigation">
        <div>
          <button
            aria-label="Pan left"
            disabled={viewport.x < 1}
            onClick={() => container.current?.scrollBy(-180, 0)}
          >
            ←
          </button>
          <button
            aria-label="Pan right"
            disabled={viewport.x + viewport.w >= 864}
            onClick={() => container.current?.scrollBy(180, 0)}
          >
            →
          </button>
          <button
            aria-label="Pan up"
            disabled={viewport.y < 1}
            onClick={() => container.current?.scrollBy(0, -120)}
          >
            ↑
          </button>
          <button
            aria-label="Pan down"
            disabled={viewport.y + viewport.h >= 519}
            onClick={() => container.current?.scrollBy(0, 120)}
          >
            ↓
          </button>
        </div>
        <svg
          viewBox="0 0 865 520"
          role="img"
          aria-label="Topology minimap with visible area"
          width="95"
          height="56"
        >
          {graph.edges.map((e) => {
            const a = position(e.caller, graph.nodes),
              b = position(e.dependency, graph.nodes);
            return (
              <line
                key={e.caller + e.dependency}
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                stroke="var(--muted)"
                strokeWidth="7"
              />
            );
          })}
          {graph.nodes.map((n) => {
            const p = position(n.service, graph.nodes);
            return (
              <rect
                key={n.service}
                x={p.x - 32}
                y={p.y - 16}
                width="64"
                height="32"
                fill={n.service === selected ? "var(--accent)" : "var(--muted)"}
              />
            );
          })}
          <rect
            x={viewport.x + 3}
            y={viewport.y + 3}
            width={Math.max(0, viewport.w - 6)}
            height={Math.max(0, viewport.h - 6)}
            fill="none"
            stroke="var(--accent)"
            strokeWidth="8"
          />
        </svg>
      </div>
      <div className="graph-key">
        <span>→ Caller to dependency</span>
        <span>Solid · sampled</span>
        <span>Dashed · declared only</span>
        <span>◆ Leading candidate</span>
      </div>
      {!matches.length && <p>No components match these filters.</p>}
      <details>
        <summary>Dependency table</summary>
        <div className="inv-table">
          <table>
            <thead>
              <tr>
                {[
                  "Caller",
                  "Dependency",
                  "Source",
                  "Calls / errors",
                  "Mean span",
                  "Last sampled",
                ].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {graph.edges
                .filter(
                  (e) => visible.has(e.caller) || visible.has(e.dependency),
                )
                .map((e) => (
                  <tr key={e.caller + e.dependency}>
                    <td>
                      <button onClick={() => choose(e.caller)}>
                        {e.caller}
                      </button>
                    </td>
                    <td>
                      <button onClick={() => choose(e.dependency)}>
                        {e.dependency}
                      </button>
                    </td>
                    <td>
                      {[e.declared && "Declared", e.samples > 0 && "Sampled"]
                        .filter(Boolean)
                        .join(" + ")}
                    </td>
                    <td>
                      {e.samples} / {e.errors}
                    </td>
                    <td>{e.mean_ms == null ? "—" : ms(e.mean_ms * 1000)}</td>
                    <td>{e.last_us ? utc(e.last_us) : "—"}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
