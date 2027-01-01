import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ChartNoAxesCombined,
  LayoutDashboard,
  Network,
  GitFork,
  ScanSearch,
  ShieldCheck,
  FileCheck2,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  RotateCcw,
  ChevronDown,
  Moon,
  Sun,
  Film,
  Layers,
} from "lucide-react";
import { useTheme } from "../src/app/theme";
import { ViewBoundary } from "../src/components/Feedback";
import { scenarios, clock, phase, label, type Scenario } from "./data";
import { Overview } from "./Overview";
import { Topology, Traces } from "./Network";
import { Investigation, Predictions, Recovery, Evidence } from "./Reports";
import "../src/styles/app.css";
import "./replay.css";

const views = [
  ["Overview", LayoutDashboard],
  ["Topology", Network],
  ["Traces", GitFork],
  ["Investigation", ScanSearch],
  ["Predictions", ChartNoAxesCombined],
  ["Recovery", ShieldCheck],
  ["Provenance", FileCheck2],
] as const;
function Replay() {
  const { theme, toggle } = useTheme();
  const [run, scenario] = useState<Scenario>(scenarios[0]!);
  const [service, select] = useState(run.service);
  const [i, index] = useState(run.review);
  const [playing, play] = useState(false);
  const [view, page] = useState("Overview");
  const heading = useRef<HTMLHeadingElement>(null);
  const frame = run.samples[i]!,
    last = run.samples.length - 1;
  const seek = (n: number) => {
    play(false);
    index(n);
  };
  const open = (v: string, s?: string) => {
    page(v);
    play(false);
    if (s) select(s);
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      index(i + 1);
      if (i + 1 === last) play(false);
    }, 1000);
    return () => clearTimeout(timer);
  }, [playing, i, last]);
  const p = { run, frame, i, seek };
  const inspect = { ...p, service, select };
  const EndIcon = theme === "dark" ? Sun : Moon;
  const chapters = [
    ["Baseline", 0],
    ["Fault onset", run.onset],
    ["Approval", run.review],
    ["Restore", run.verification[0]!],
    ["Verified", run.verification.at(-1)!],
  ] as const;
  const text = phase(run, i);
  return (
    <div className="shell">
      <a className="skip" href="#content">
        Skip to replay
      </a>
      <aside className="rail">
        <div className="brand">
          <span className="mark">
            <Activity size={22} />
          </span>
          <span>
            Sentinel<span className="accent">AI</span>
          </span>
        </div>
        <nav aria-label="Replay views">
          <div className="eyebrow">Workspace</div>
          {views.map(([name, Icon]) => (
            <button
              key={name}
              aria-current={name === view ? "page" : undefined}
              onClick={() => open(name)}
            >
              <Icon size={18} />
              {name}
            </button>
          ))}
        </nav>
        <div className="railEnd">
          <Layers size={19} />
          <span>
            Commerce<small>Simulator · {frame.trace.length} services</small>
          </span>
        </div>
      </aside>
      <div className="workspace">
        <div className="bar">
          <strong>
            <Layers size={16} /> Commerce <span>/</span> {view}
          </strong>
          <span className="notice">
            <Film size={16} />
            Recorded simulator replay · No live backend
          </span>
          <button
            className="icon"
            aria-label={
              "Use " + (theme === "dark" ? "light" : "dark") + " theme"
            }
            onClick={toggle}
          >
            <EndIcon size={18} />
          </button>
        </div>
        <main id="content" tabIndex={-1}>
          <div className="titleLine">
            <div>
              <span className="eyebrow">Scenario</span>
              <h1 tabIndex={-1} ref={heading}>
                <span className="sr">{view} · </span>
                {label(run.key)} <ChevronDown size={21} />
                <select
                  aria-label="Select scenario"
                  value={run.key}
                  onChange={(e) => {
                    const next = scenarios.find(
                      (r) => r.key === e.target.value,
                    )!;
                    scenario(next);
                    select(next.service);
                    seek(next.review);
                  }}
                >
                  {scenarios.map((r) => (
                    <option key={r.key} value={r.key}>
                      {label(r.key)}
                    </option>
                  ))}
                </select>
              </h1>
            </div>
            <span
              className={
                "tag stage " +
                (i >= run.onset && i <= run.review
                  ? "critical"
                  : i === 17 || i === 18
                    ? ""
                    : "good")
              }
            >
              <i />
              {text}
            </span>
          </div>
          <section aria-label="Replay controls" className="panel controls">
            <div className="player">
              <button
                className="icon"
                onClick={() => seek(0)}
                aria-label="Reset replay"
              >
                <RotateCcw size={17} />
              </button>
              <button
                className="icon"
                disabled={!i}
                onClick={() => seek(i - 1)}
                aria-label="Previous interval"
              >
                <SkipBack size={17} />
              </button>
              <button
                className="icon start"
                aria-label={playing ? "Pause replay" : "Play replay"}
                onClick={() => {
                  if (i === last) index(0);
                  play(!playing);
                }}
              >
                {playing ? (
                  <Pause fill="currentColor" size={17} />
                ) : (
                  <Play fill="currentColor" size={17} />
                )}
              </button>
              <button
                className="icon"
                disabled={i === last}
                onClick={() => seek(i + 1)}
                aria-label="Next interval"
              >
                <SkipForward size={17} />
              </button>
              <time>
                {clock(i)} <span>/ {clock(last)}</span>
              </time>
            </div>
            <input
              className="scrub"
              type="range"
              aria-label="Replay timeline"
              min="0"
              max={last}
              value={i}
              aria-valuetext={clock(i) + " " + text}
              onChange={(e) => seek(+e.target.value)}
            />
            <small>5× playback</small>
            <div className="chapters">
              {chapters.map(([name, n], j) => (
                <button
                  key={n}
                  aria-pressed={
                    i >= n && i < (chapters[j + 1]?.[1] ?? Infinity)
                  }
                  onClick={() => seek(n)}
                >
                  <time>{clock(n)}</time>
                  {name}
                </button>
              ))}
            </div>
            <span className="sr" role="status">
              {label(run.key)} · {view} · {playing ? "Playing" : "Paused"} ·{" "}
              {clock(i)} · {text} · interval {i + 1} of {last + 1}
            </span>
          </section>
          <ViewBoundary key={run.key + view}>
            {view === "Overview" && <Overview p={p} open={open} />}
            {view === "Topology" && <Topology {...inspect} />}
            {view === "Traces" && <Traces {...inspect} />}
            {view === "Investigation" && <Investigation run={run} />}
            {view === "Predictions" && <Predictions {...p} />}
            {view === "Recovery" && <Recovery {...p} />}
            {view === "Provenance" && <Evidence run={run} />}
          </ViewBoundary>
        </main>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<Replay />);
