import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { dialogFocus } from "../components/dialogFocus";
import { hosted } from "../services/probes";
import {
  Activity,
  ArrowUpRight,
  Check,
  ChevronRight,
  Clock3,
  History as HistoryIcon,
  Menu,
  Monitor,
  BrainCircuit,
  ShieldCheck,
  ChartColumn,
  ScrollText,
  Settings2,
  Moon,
  PanelLeft,
  RefreshCw,
  Search,
  SquareTerminal,
  Sun,
  X,
} from "lucide-react";
import {
  Link,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router";
import { useQuery } from "@tanstack/react-query";
import { checkSystem, clock, type Run } from "../services/probes";
import { Health, History } from "../features/Health";
import { Empty, ViewBoundary } from "../components/Feedback";
import { useTheme } from "./theme";
import { views } from "./views";

const MonitorView = lazy(() => import("../features/telemetry/Monitor"));
const pages = [
  { path: "/monitor", name: "Operational overview", icon: Monitor },
  { path: "/", name: "System health", icon: Activity },
  { path: "/history", name: "Check history", icon: HistoryIcon },
];
export function App() {
  const { theme, toggle } = useTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [overlay, setOverlay] = useState<"search" | "nav" | null>(null);
  const [search, setSearch] = useState("");
  const [current, setCurrent] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const navigate = useNavigate(),
    location = useLocation();
  const page = pages.find((p) => p.path === location.pathname);
  const monitoring = page?.path === "/monitor";
  const params = new URLSearchParams(location.search);
  const view = params.get("view") ?? "monitor";
  const titles: Record<string, string> = views;
  const logsSection = view === "monitor" && params.get("section") === "logs";
  const pageTitle = monitoring
    ? (titles[view] ?? "Operational overview")
    : page?.name || "Page unavailable";
  const [tools, mount] = useState<HTMLDivElement | null>(null);
  const shortcuts = [
    {
      label: "Investigator",
      icon: BrainCircuit,
      view: "incidents",
      key: "desk",
      value: "investigate",
    },
    {
      label: "Remediation",
      icon: ShieldCheck,
      view: "incidents",
      key: "desk",
      value: "remediate",
    },
    {
      label: "Model performance",
      icon: ChartColumn,
      view: "predictions",
      key: "panel",
      value: "performance",
    },
    {
      label: "Application logs",
      icon: ScrollText,
      view: "monitor",
      key: "section",
      value: "logs",
    },
  ];
  useEffect(() => {
    if (monitoring && !logsSection) {
      document.getElementById("main")?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }, [monitoring, view, logsSection]);
  const history = page?.path === "/history";
  const runs = useRef<Run[]>([]);
  const query = useQuery({
    queryKey: ["native", "foundation-probes"],
    // Let a loopback request determine reachability even when the browser reports offline.
    networkMode: "always",
    queryFn: async ({ signal }) => {
      const run = await checkSystem(signal);
      if (!signal.aborted) runs.current = [run, ...runs.current].slice(0, 20);
      return run;
    },
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    staleTime: Infinity,
  });
  useEffect(() => {
    document.title = pageTitle + " · SentinelAI";
  }, [pageTitle]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (monitoring || document.querySelector("dialog[open]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearch("");
        setCurrent(0);
        setOverlay("search");
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [monitoring]);
  useEffect(() => {
    if (overlay) {
      if (!dialog.current?.open) dialog.current?.showModal();
      if (overlay === "search") searchInput.current?.focus();
    } else dialog.current?.close();
  }, [overlay]);
  const found = pages.filter((p) =>
    p.name.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const go = (path: string) => {
    setOverlay(null);
    navigate(path);
  };
  const toggleSearch = () => {
    setSearch("");
    setCurrent(0);
    setOverlay("search");
  };
  const nav = (
    <nav aria-label="Console navigation">
      {monitoring && (
        <>
          <span className="nav-label">Quick access</span>
          {shortcuts.map(({ label, icon: Icon, view: target, key, value }) => {
            const next = new URLSearchParams(params);
            next.delete("section");
            next.delete("desk");
            next.set("view", target);
            next.set(key, value);
            return (
              <Link
                key={label}
                to={"/monitor?" + next}
                title={label}
                aria-label={label}
                onClick={() => setOverlay(null)}
                className={
                  view === target && params.get(key) === value ? "active" : ""
                }
              >
                <Icon size={17} />
                <span>{label}</span>
              </Link>
            );
          })}
          <Link
            to={
              "/auth/workspace" +
              (params.has("w")
                ? "?w=" + encodeURIComponent(params.get("w")!)
                : "")
            }
            title="Workspace settings"
            aria-label="Workspace settings"
            onClick={() => setOverlay(null)}
          >
            <Settings2 size={17} />
            <span>Workspace settings</span>
          </Link>
          <span className="nav-label">Diagnostics</span>
        </>
      )}
      {pages
        .filter((p) => !monitoring || p.path !== "/monitor")
        .map(({ path, name, icon: Icon }) => (
          <NavLink
            key={path}
            to={path}
            aria-label={name}
            end
            title={name}
            onClick={() => setOverlay(null)}
          >
            <Icon size={18} />
            <span>{name}</span>
          </NavLink>
        ))}
    </nav>
  );
  const connected = query.data?.results[0]?.state === "passed";
  return (
    <div className={"shell " + (collapsed ? "compact" : "")}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <aside className="rail">
        <Link className="brand" to="/" aria-label="SentinelAI home">
          <span className="mark">
            <Activity size={22} />
          </span>
          <span>
            Sentinel<span className="accent">AI</span>
          </span>
        </Link>
        <div className="nav-zone">
          {!monitoring && <div className="nav-label">Workspace</div>}
          {nav}
        </div>
        <div className="rail-foot">
          <div className="runtime">
            <SquareTerminal size={20} />
            <span>
              <strong>{hosted ? "Hosted demo" : "Local runtime"}</strong>
              <small>
                {query.isFetching
                  ? "Checking API"
                  : connected
                    ? "API passed"
                    : "API unavailable"}{" "}
                {query.data && clock(query.data.time)}
              </small>
            </span>
          </div>
          <button
            className="collapse"
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <PanelLeft size={16} />
            <span>Collapse sidebar</span>
          </button>
        </div>
      </aside>
      <div className="work">
        <header className="console-bar">
          <button
            className="mobile-menu icon-btn"
            aria-label="Open navigation"
            onClick={() => setOverlay("nav")}
          >
            <Menu />
          </button>
          <span className="crumb">
            <Monitor size={15} />
            SentinelAI
            <ChevronRight size={13} />
            <b>{pageTitle}</b>
          </span>
          <div className="tools">
            {monitoring && tools && (
              <span className="skip" aria-live="polite">
                {pageTitle}
              </span>
            )}
            <div className="workspace-tools" ref={mount} />
            {!monitoring && (
              <>
                <Link to="/auth/login">Account access</Link>
                <button
                  className="search"
                  onClick={toggleSearch}
                  aria-label="Search pages"
                >
                  <Search size={15} />
                  <span>Search pages</span>
                  <kbd>Ctrl K</kbd>
                </button>
              </>
            )}
            <button
              className="icon-btn"
              onClick={toggle}
              aria-label={
                "Use " + (theme === "light" ? "dark" : "light") + " theme"
              }
            >
              {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
            </button>
          </div>
        </header>
        <main id="main" tabIndex={-1}>
          {!monitoring && (
            <>
              <div className="context">
                <span className="eyebrow">Operations console</span>
                <span className="local">
                  <span className="dot" />
                  {hosted ? "Hosted" : "Local"}
                </span>
              </div>

              <div className="page-heading">
                <div>
                  <h1>{page?.name || "Page unavailable"}</h1>
                  <p>
                    {history
                      ? "The last 20 check runs in this browser session."
                      : page
                        ? "API and storage availability for this environment."
                        : "This address has no console view."}
                  </p>
                </div>
                {page && !monitoring && (
                  <button
                    className="action"
                    aria-disabled={query.isFetching}
                    onClick={() => {
                      if (!query.isFetching) void query.refetch();
                    }}
                  >
                    <RefreshCw size={15} />
                    {query.isFetching ? "Checking…" : "Run checks"}
                  </button>
                )}
              </div>
            </>
          )}
          <ViewBoundary key={location.pathname}>
            <Routes>
              <Route
                path="/monitor"
                element={
                  <Suspense fallback={<p role="status">Opening telemetry…</p>}>
                    <MonitorView tools={tools} />
                  </Suspense>
                }
              />
              <Route path="/" element={<Health run={query.data} />} />
              <Route
                path="/history"
                element={<History runs={runs.current} />}
              />
              <Route
                path="*"
                element={
                  <Link to="/">
                    Return to system health <ArrowUpRight size={15} />
                  </Link>
                }
              />
            </Routes>
          </ViewBoundary>
          {!monitoring && (
            <footer>
              <span>
                <span className={"dot " + (connected ? "positive" : "")} />
                {query.isFetching
                  ? "Checking connection"
                  : connected
                    ? "API passed at last check"
                    : "API unavailable"}
              </span>
              <span>
                <Clock3 size={13} />
                {query.data
                  ? "Last checked " + clock(query.data.time)
                  : "Awaiting first check"}
              </span>
            </footer>
          )}
        </main>
      </div>
      <dialog
        ref={dialog}
        {...dialogFocus}
        onClose={() => setOverlay(null)}
        aria-labelledby="dialog-title"
      >
        <div className="modal-head">
          <h2 id="dialog-title">
            {overlay === "nav" ? "Workspace navigation" : "Search pages"}
          </h2>
          <button
            className="icon-btn"
            aria-label="Close dialog"
            onClick={() => setOverlay(null)}
          >
            <X size={17} />
          </button>
        </div>
        {overlay === "nav" ? (
          nav
        ) : (
          <>
            <label className="search-input">
              <Search size={16} />
              <input
                ref={searchInput}
                aria-label="Page name"
                placeholder="Find a console page…"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setCurrent(0);
                }}
                onKeyDown={(e) => {
                  if (!found.length) return;
                  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    setCurrent(
                      (current +
                        (e.key === "ArrowDown" ? 1 : -1) +
                        found.length) %
                        found.length,
                    );
                  }
                  if (e.key === "Enter" && found[current])
                    go(found[current].path);
                }}
              />
            </label>
            {found.length ? (
              found.map((p, i) => (
                <button
                  key={p.path}
                  className={"result " + (i === current ? "active" : "")}
                  onClick={() => go(p.path)}
                >
                  <p.icon size={16} />
                  {p.name}
                  {p.path === location.pathname && <Check size={14} />}
                </button>
              ))
            ) : (
              <Empty title="No pages found">Try another page name.</Empty>
            )}
          </>
        )}
      </dialog>
    </div>
  );
}
