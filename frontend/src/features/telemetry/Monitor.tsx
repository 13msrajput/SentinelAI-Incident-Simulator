import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { deadline, subscribe } from "../../services/admission";
import { Link, useSearchParams } from "react-router";
import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  account,
  AccessError,
  type Session,
  type Workspace,
} from "../../services/identity";
import { Transfer } from "./Transfer";
import { LogDetail } from "./LogDetail";
import { Controls } from "./Controls";
import { Metrics } from "./Metrics";
import { Detection } from "./Detection";
import {
  type Catalog,
  type Logs,
  type Overview,
  type SimulationUpdate,
} from "./data";
import {
  Activity,
  Network,
  ChartGantt,
  TriangleAlert,
  ChartSpline,
  BookOpen,
} from "lucide-react";
import { useIncidentRead, type Analytics } from "../incidents/data";
import { WorkspaceTools, distinct, type Notice } from "./WorkspaceTools";
import { views } from "../../app/views";
import "./monitor.css";
const icons = {
  monitor: Activity,
  topology: Network,
  traces: ChartGantt,
  incidents: TriangleAlert,
  predictions: ChartSpline,
  runbooks: BookOpen,
};
type Tools = { tools: HTMLDivElement | null };

const Investigation = lazy(() => import("../investigation/Investigation"));
const Incidents = lazy(() => import("../incidents/Incidents"));
const Predictions = lazy(() => import("../prediction/Predictions"));
const Library = lazy(() => import("../knowledge/Library"));

const options = {
  queries: {
    retry: false,
    networkMode: "always" as const,
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: () => Date.now() >= deadline(),
    refetchOnReconnect: () => Date.now() >= deadline(),
  },
};
export default function Monitor({ tools }: Tools) {
  const [client] = useState(() => new QueryClient({ defaultOptions: options }));
  return (
    <QueryClientProvider client={client}>
      <Admission tools={tools} />
    </QueryClientProvider>
  );
}
function Admission({ tools }: Tools) {
  const [params] = useSearchParams(),
    cache = useQueryClient();
  const [ended, setEnded] = useState(false);
  const session = useQuery({
    queryKey: ["session"],
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
    enabled: !ended,
    queryFn: ({ signal }) =>
      account<Session>("/auth/session", "GET", undefined, signal),
  });
  useEffect(() => {
    if (ended) return;
    const renew = () => void cache.invalidateQueries({ queryKey: ["session"] });
    // A terminal denial cannot be renewed. Refetching here re-emits the same 401.
    const end = () => {
      setEnded(true);
      void cache.cancelQueries();
    };
    window.addEventListener("sentinel-session-ended", end);
    window.addEventListener("sentinel-session-refreshed", renew);
    const timer =
      session.data &&
      window.setTimeout(
        renew,
        Math.max(100, session.data.expires_at * 1000 - Date.now()),
      );
    return () => {
      clearTimeout(timer);
      window.removeEventListener("sentinel-session-ended", end);
      window.removeEventListener("sentinel-session-refreshed", renew);
    };
  }, [cache, session.data, ended]);
  if (ended || session.isError)
    return (
      <p role="alert">
        {ended ||
        (session.error instanceof AccessError && session.error.status === 401)
          ? "Your session ended. Sign in again or start a new demo."
          : "Workspace access unavailable. Check the API and sign-in connection."}{" "}
        {!ended && session.isError && (
          <button
            disabled={session.isFetching}
            onClick={() => void session.refetch()}
          >
            Retry workspace access
          </button>
        )}{" "}
        <Link to="/auth/login">Open account access</Link>
      </p>
    );
  if (session.isPending) return <p role="status">Checking workspace access…</p>;
  const w = params.has("w")
    ? session.data.workspaces.find((w) => w.id === params.get("w"))
    : session.data.workspaces[0];
  return w ? (
    <Dashboard
      tools={tools}
      key={w.id + session.data.profile?.id}
      workspace={w}
    />
  ) : (
    <Link to="/auth/workspace">Select a workspace</Link>
  );
}
function transient(error: unknown) {
  return (
    !(error instanceof AccessError) ||
    [408, 412, 500, 502, 503, 504].includes(error.status)
  );
}

function simulationError(error: unknown, recovering: boolean) {
  if (recovering)
    return "Simulator update interrupted. Checking the current run before the next automatic tick.";
  if (error instanceof AccessError) {
    if (error.reason === "telemetry_workspace")
      return "Workspace telemetry limit reached. Use a fresh demo or refresh after retention frees space.";
    if (error.reason === "telemetry_storage")
      return "Telemetry storage is full. Refresh after retention frees space.";
    if (error.reason === "simulation_runs")
      return "Workspace run limit reached. Refresh after older runs expire.";
    if (error.status === 429)
      return "Request limit reached. Refresh to check the saved step before continuing.";
    if (error.status === 412)
      return "The run changed in another session. Refresh to check the latest step.";
    if (error.status === 403)
      return "Your current role cannot control this simulation.";
  }
  return "Simulator update failed. Refresh to check the latest saved step before continuing.";
}

function Dashboard({ workspace, tools }: { workspace: Workspace } & Tools) {
  const limit = useSyncExternalStore(subscribe, deadline);
  const [checked, setChecked] = useState(() => Date.now());
  const [elapsed, setElapsed] = useState(0);
  const interrupted = limit > checked;
  const waiting = interrupted && limit > elapsed;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setTimeout(
      () => setElapsed(limit),
      Math.max(0, limit - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [limit, waiting]);
  const [params, setParams] = useSearchParams();
  const view = params.get("view") ?? "monitor";
  const [alerts, remember] = useState<Notice[]>([]);
  const section = params.get("section");
  useEffect(() => {
    if (section === "logs" && view === "monitor") {
      const logs = document.getElementById("log-search");
      logs?.focus();
      logs?.scrollIntoView({ block: "center" });
    }
  }, [view, section]);
  const investigating = view === "topology" || view === "traces";
  const incidentView = view === "incidents";
  const libraryView = view === "runbooks";
  const predictive = view === "predictions";
  const monitoring =
    !investigating && !incidentView && !libraryView && !predictive;
  const advancing = monitoring || predictive;
  function filter(key: string, value: string) {
    const p = new URLSearchParams(params);
    p.delete("cursor");
    p.delete("section");
    if (key === "view" || key === "environment") {
      p.delete("desk");
      p.delete("job");
    }
    if (key === "environment") {
      for (const field of [
        "service",
        "trace",
        "group",
        "until",
        "evidence",
        "investigationRun",
        "traceService",
        "traceStatus",
        "traceSearch",
        "tracePage",
        "minMs",
        "span",
        "incident",
        "inc_service",
        "incOffset",
      ])
        p.delete(field);
    }
    if (value) p.set(key, value);
    else p.delete(key);
    setParams(p, { replace: !["view", "panel", "environment"].includes(key) });
  }
  const env =
    workspace.role !== "demo" && params.get("environment") === "application"
      ? "application"
      : "commerce";
  const service =
    params.get("service") || (env === "commerce" ? "gateway" : "sentinel-api");
  const minutes = params.get("minutes") || "1",
    severity = params.get("severity") || "",
    search = params.get("search") || "",
    cursor = params.get("cursor") || "";
  const base = "/workspaces/" + workspace.id,
    cache = useQueryClient();
  const key = [workspace.id, env];
  const [text, setText] = useState(search);
  const catalog = useQuery({
    queryKey: [...key, "catalog"],
    retry: (count, error) => count < 1 && transient(error),
    retryDelay: 2000,
    queryFn: ({ signal }) =>
      account<Catalog>(
        base + "/telemetry/catalog?environment_id=" + env,
        "GET",
        undefined,
        signal,
      ),
    refetchInterval: (query) =>
      !interrupted &&
      query.state.data?.run?.state === "running" &&
      workspace.role === "viewer"
        ? 6000
        : false,
  });
  const run = catalog.data?.run;
  const version = run?.version;
  const previousRun = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (env !== "commerce" || !catalog.isSuccess) return;
    const previous = previousRun.current;
    previousRun.current = run?.id ?? null;
    // A replacement run can also arrive through reconciliation after a lost
    // response. Drop the hidden selection without redirecting an open case.
    if (
      previous === undefined ||
      previous === previousRun.current ||
      incidentView ||
      !params.has("incident")
    )
      return;
    const next = new URLSearchParams(params);
    for (const key of ["incident", "job", "desk", "incOffset"])
      next.delete(key);
    setParams(next, { replace: true });
  }, [env, catalog.isSuccess, run?.id, incidentView, params, setParams]);
  const scope = new URLSearchParams({ environment_id: env, minutes });
  if (run) scope.set("run_id", run.id);
  const counts = useIncidentRead<Analytics>(
    base + "/environments/" + env + "/incidents",
    "/analytics",
    monitoring,
  );
  const summary = useQuery({
    enabled: monitoring && !!catalog.data,
    queryKey: [...key, "overview", minutes, run?.id],
    queryFn: ({ signal }) =>
      account<Overview>(base + "/overview?" + scope, "GET", undefined, signal),
  });
  const logScope = new URLSearchParams(scope);
  logScope.set("service_id", service);
  if (severity) logScope.set("severity", severity);
  if (search) logScope.set("search", search);
  if (cursor) logScope.set("cursor", cursor);
  const logs = useQuery({
    enabled: monitoring && !!catalog.data,
    queryKey: [...key, "logs", logScope.toString()],
    queryFn: ({ signal }) =>
      account<Logs>(base + "/logs?" + logScope, "GET", undefined, signal),
  });
  useEffect(() => {
    if (version === undefined) return;
    void cache.invalidateQueries({
      queryKey: [workspace.id, env, "outlook", "points"],
    });
    void cache.invalidateQueries({
      queryKey: [
        "incidents",
        "/workspaces/" + workspace.id + "/environments/" + env + "/incidents",
        "/analytics",
      ],
    });
    for (const collection of ["overview", "logs", "detection"])
      void cache.invalidateQueries({
        queryKey: [workspace.id, env, collection],
      });
  }, [version, cache, workspace.id, env, run?.id]);
  const [tickFailures, setTickFailures] = useState(0);
  const changes = useMutation({
    networkMode: "always",
    mutationFn: ({
      action,
      extra,
    }: {
      action: string;
      extra?: Record<string, unknown>;
    }) =>
      action === "start"
        ? account<SimulationUpdate>(base + "/simulation-runs", "POST", extra)
        : account<SimulationUpdate>(
            base + "/simulation-runs/" + run?.id,
            "POST",
            {
              action,
              version,
              ...extra,
            },
          ),
    onSuccess: async ({ capacity, ...result }, command) => {
      setTickFailures(0);
      if (command.action === "fault")
        void cache.invalidateQueries({
          queryKey: [
            "workspace-tools",
            base + "/environments/" + env + "/incidents",
            "/activity",
          ],
        });
      await cache.cancelQueries({ queryKey: [...key, "catalog"] });
      cache.setQueryData<Catalog>([...key, "catalog"], (old) =>
        old ? { ...old, run: result, capacity } : old,
      );
    },
    onError: async (error, command) => {
      if (command.action === "tick") setTickFailures((n) => n + 1);
      // An interrupted write may have committed. Reconcile before issuing a new tick.
      if (
        error instanceof AccessError &&
        [401, 403, 429].includes(error.status) &&
        error.reason !== "telemetry_workspace"
      )
        return;
      await catalog.refetch();
    },
  });
  const mutate = changes.mutate;
  const room = catalog.data?.capacity;
  const required =
    (run && run.state !== "stopped" ? room?.tick : room?.start) ?? 0;
  const full = !!room && room.remaining < required;
  const error = changes.error;
  const retryTick =
    changes.isError &&
    changes.variables?.action === "tick" &&
    tickFailures <= 2 &&
    !catalog.isError &&
    !full &&
    run?.state === "running" &&
    transient(error);
  const blocked =
    interrupted || full || (changes.isError && !retryTick) || catalog.isError;
  const readError = monitoring && (summary.isError || logs.isError);
  const runId = run?.id;
  const running = run?.state === "running";
  useEffect(() => {
    if (
      !advancing ||
      env !== "commerce" ||
      !running ||
      workspace.role === "viewer" ||
      changes.isPending ||
      catalog.isFetching ||
      blocked
    )
      return;
    const t = window.setInterval(
      () => {
        if (document.visibilityState === "visible" && deadline() <= checked)
          mutate({ action: "tick" });
      },
      retryTick ? 5500 * Math.max(1, tickFailures) : 5500,
    );
    return () => clearInterval(t);
  }, [
    runId,
    version,
    running,
    env,
    workspace.role,
    changes.isPending,
    catalog.isFetching,
    blocked,
    mutate,
    advancing,
    retryTick,
    tickFailures,
    checked,
  ]);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const t = setInterval(() => {
      if (!document.hidden) setNow(Date.now());
    }, 15000);
    return () => clearInterval(t);
  }, []);
  async function refresh() {
    if (interrupted) {
      if (waiting) return;
      const result = await catalog.refetch();
      if (!result.isSuccess) return;
      setChecked(limit);
    }
    setTickFailures(0);
    changes.reset();
    void cache.invalidateQueries({
      queryKey: ["incidents", base + "/environments/" + env + "/incidents"],
    });
    void cache.invalidateQueries({
      queryKey: key,
      predicate: (q) => !interrupted || q.queryKey[2] !== "catalog",
    });
    void cache.invalidateQueries({
      queryKey: ["investigation", base + "/investigation"],
    });
    void cache.invalidateQueries({ queryKey: [workspace.id, "model"] });
  }
  return (
    <div className="monitor">
      <WorkspaceTools
        host={tools}
        workspace={workspace}
        env={env}
        catalog={catalog.data}
        drift={env === "commerce" ? alerts : []}
      />
      <nav className="investigation-nav" aria-label="Operational views">
        {Object.entries(views).map(([id, title]) => {
          const Icon = icons[id as keyof typeof icons];
          return (
            <button
              key={id}
              aria-label={title}
              aria-pressed={view === id}
              onClick={() => filter("view", id)}
            >
              <Icon size={16} />
              <span>
                {id === "topology"
                  ? "Topology"
                  : id === "traces"
                    ? "Traces"
                    : title}
              </span>
            </button>
          );
        })}
      </nav>
      <div className="monitor-toolbar">
        <div className="workspace-name">
          {monitoring && <h1>Operational overview</h1>}
          <Link to={"/auth/workspace?w=" + workspace.id}>
            {workspace.name}
          </Link>{" "}
          <small>· {workspace.role}</small>
        </div>
        <label>
          Environment
          <select
            value={env}
            onChange={(e) => filter("environment", e.target.value)}
          >
            <option value="commerce">Commerce · simulated</option>
            {workspace.role !== "demo" && (
              <option value="application">Application · ingested</option>
            )}
          </select>
        </label>
        {!incidentView && !libraryView && (
          <>
            <label>
              Service
              <select
                value={service}
                onChange={(e) => filter("service", e.target.value)}
              >
                {(catalog.data?.services ?? [service]).map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            {!predictive && (
              <label>
                {run?.state === "running"
                  ? "Time range · simulation clock"
                  : "Time range"}
                <select
                  value={minutes}
                  onChange={(e) => filter("minutes", e.target.value)}
                >
                  {[1, 15, 60, 1440].map((n) => (
                    <option key={n} value={n}>
                      {n === 1440 ? "24 hours" : n + " min"}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </>
        )}
        <button
          onClick={refresh}
          disabled={
            changes.isPending || waiting || (interrupted && catalog.isFetching)
          }
        >
          Refresh
        </button>
      </div>
      <div role="status" aria-atomic="true" className="admission-status">
        {interrupted && (
          <p className="monitor-warning">
            {waiting
              ? "Request limit reached. Automatic updates paused. Refresh will be available when the wait ends."
              : catalog.isError
                ? "Saved run unavailable. Check the connection and select Refresh again."
                : "Select Refresh to check the saved run and resume updates. No command will be repeated."}
          </p>
        )}
      </div>
      {!interrupted &&
        advancing &&
        (full ||
          changes.isError ||
          tickFailures > 0 ||
          catalog.isError ||
          readError) && (
          <div role="alert" className="monitor-warning">
            {full && room ? (
              <>
                Workspace telemetry limit reached. {room.remaining} event slots
                remain.{" "}
                {run && run.state !== "stopped"
                  ? "The next step"
                  : "Starting traffic"}{" "}
                needs {required}. Collection is blocked. Use a fresh demo or
                refresh after seven-day retention frees space. Stopping or
                resetting does not free space.
              </>
            ) : changes.isError ? (
              simulationError(error, retryTick)
            ) : tickFailures > 0 ? (
              "Simulator update interrupted. Reconciling the saved step."
            ) : (
              "Telemetry unavailable. Check the connection and refresh."
            )}
            {error instanceof AccessError && error.requestId && (
              <> Request {error.requestId}.</>
            )}
          </div>
        )}
      {predictive ? (
        env !== "commerce" ? (
          <p>
            Predictions use Commerce simulator metrics only. Switch environment
            to Commerce to review them.
          </p>
        ) : (
          <Suspense fallback={<p role="status">Loading predictions…</p>}>
            <Predictions
              notify={(rows) =>
                remember((prev) => distinct([...rows, ...prev]))
              }
              interrupted={blocked || tickFailures > 0 || changes.isError}
              key={service + run?.id}
              workspace={workspace}
              service={service}
              run={run}
              panel={params.get("panel") ?? "live"}
              select={(value) => filter("panel", value)}
              monitor={() => filter("view", "monitor")}
              incidents={() => filter("view", "incidents")}
            />
          </Suspense>
        )
      ) : libraryView ? (
        <Suspense fallback={<p role="status">Loading knowledge library…</p>}>
          <Library
            key={workspace.id + params.get("book") + params.get("edition")}
            workspace={workspace}
            services={catalog.data?.services ?? []}
          />
        </Suspense>
      ) : incidentView ? (
        <Suspense fallback={<p role="status">Loading incident workspace…</p>}>
          <Incidents
            key={env}
            workspace={workspace}
            env={env}
            currentRun={catalog.isSuccess ? run : undefined}
            services={catalog.data?.services ?? []}
          />
        </Suspense>
      ) : investigating ? (
        <Suspense fallback={<p role="status">Loading investigation…</p>}>
          <Investigation
            key={[
              workspace.id,
              env,
              minutes,
              params.get("investigationRun") || run?.id,
            ].join("/")}
            wid={workspace.id}
            env={env}
            run={run?.id}
            minutes={minutes}
            service={service}
            choose={(s) => filter("service", s)}
          />
        </Suspense>
      ) : (
        <>
          {!catalog.isError && summary.isPending && (
            <p className="freshness" role="status">
              Loading telemetry…
            </p>
          )}
          {summary.data && !summary.isError && (
            <p className="freshness">
              {run?.state === "stopped" || run?.state === "paused"
                ? "Historical · "
                : ""}

              {summary.data.latest_us === null
                ? "No observations in this window"
                : (now -
                    (run && summary.data.latest_received_at != null
                      ? summary.data.latest_received_at * 1000
                      : summary.data.latest_us / 1000) >
                  30000
                    ? "Stale observations"
                    : run?.state === "running" && !blocked
                      ? "Live · Latest observation"
                      : "Latest observation") +
                  " · " +
                  new Date(summary.data.latest_us / 1000)
                    .toISOString()
                    .slice(11, 19) +
                  " UTC"}
            </p>
          )}
          {env === "commerce" && run?.state === "stopped" && (
            <p className="freshness">
              Traffic stopped. Current metrics, logs and service health use the
              selected rolling window. Widen the time range to see earlier
              samples.
            </p>
          )}
          <div
            className="overview-strip panel"
            aria-label="Operational summary"
            role="region"
          >
            <div>
              <span>Reporting services</span>
              <strong>
                {!summary.data ||
                summary.isError ||
                !Object.keys(summary.data.health).length
                  ? "Unavailable"
                  : Object.values(summary.data.health).filter(
                      (h) => h === "healthy",
                    ).length +
                    " / " +
                    Object.keys(summary.data.health).length +
                    " healthy"}
              </strong>
            </div>
            <div>
              <span>Degraded services</span>
              <strong className="unavailable">
                {summary.data &&
                !summary.isError &&
                Object.keys(summary.data.health).length
                  ? Object.values(summary.data.health).filter(
                      (h) => h === "degraded",
                    ).length
                  : "—"}
              </strong>
            </div>
            <button onClick={() => filter("view", "incidents")}>
              <span>Active incidents</span>
              <strong>{counts.isSuccess ? counts.data.active : "—"}</strong>
            </button>
            <div>
              <span>Critical · 90 days</span>
              <strong
                className={counts.data?.by_severity.critical ? "failed" : ""}
              >
                {counts.isSuccess
                  ? (counts.data.by_severity.critical ?? 0)
                  : "—"}
              </strong>
            </div>
            <div>
              <span>Mean resolution · 90 days</span>
              <strong>
                {counts.isSuccess && counts.data.resolve.mean_seconds != null
                  ? counts.data.resolve.mean_seconds.toFixed(1) + " s"
                  : "—"}
              </strong>
            </div>
          </div>
          <div className="monitor-grid">
            <div className="primary">
              {!catalog.isError && summary.isPending && (
                <div className="skeleton pending-metrics" aria-hidden="true">
                  Service metrics
                </div>
              )}
              {summary.data && !summary.isError && (
                <Metrics
                  key={env + service}
                  data={summary.data}
                  service={service}
                />
              )}
              {env === "commerce" && (
                <Detection
                  key={[run?.id, service, minutes].join("/")}
                  wid={workspace.id}
                  run={run?.id}
                  service={service}
                  minutes={minutes}
                  canReview={!["viewer", "demo"].includes(workspace.role)}
                />
              )}
              <section className="panel">
                <div className="panel-title">
                  <h2>Application logs</h2>
                  <code>{service}</code>
                </div>
                <form
                  className="log-filters"
                  onSubmit={(e) => {
                    e.preventDefault();
                    filter("search", text.trim());
                  }}
                >
                  <label>
                    Search logs
                    <input
                      id="log-search"
                      value={text}
                      maxLength={64}
                      onChange={(e) => setText(e.target.value)}
                    />
                  </label>
                  <button>Search</button>
                  <label>
                    Severity
                    <select
                      value={severity}
                      onChange={(e) => filter("severity", e.target.value)}
                    >
                      <option value="">All severities</option>
                      {["info", "warning", "error", "critical"].map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  </label>
                </form>
                {!catalog.isError && logs.isPending && (
                  <p role="status">Loading application logs…</p>
                )}
                {logs.data && !logs.isError && (
                  <div
                    className="log-rows"
                    tabIndex={0}
                    role="region"
                    aria-label="Matching log entries"
                  >
                    {logs.data.items.length === 0 && <p>No matching logs.</p>}
                    {logs.data.items.map((row) => (
                      <LogDetail
                        key={row.event_id}
                        base={base}
                        row={row}
                        traceHref={
                          row.trace_id
                            ? "/monitor?" +
                              new URLSearchParams({
                                w: workspace.id,
                                environment: env,
                                service,
                                minutes,
                                view: "traces",
                                trace: row.trace_id,
                                span: row.span_id ?? "",
                                investigationRun: run?.id ?? "",
                              })
                            : undefined
                        }
                      />
                    ))}
                    {logs.data.next_cursor && (
                      <button
                        onClick={() => filter("cursor", logs.data.next_cursor!)}
                      >
                        Older logs
                      </button>
                    )}
                    {cursor && (
                      <button onClick={() => filter("cursor", "")}>
                        Newest logs
                      </button>
                    )}
                  </div>
                )}
              </section>
            </div>
            <aside className="primary">
              {env === "commerce" &&
                workspace.role !== "viewer" &&
                catalog.data && (
                  <Controls
                    catalog={catalog.data}
                    busy={interrupted || changes.isPending || catalog.isError}
                    execute={(action, extra) => mutate({ action, extra })}
                  />
                )}
              {catalog.data && summary.data && !summary.isError && (
                <section className="panel">
                  <div className="panel-title">
                    <h2>Service health</h2>
                  </div>
                  <div className="service-list">
                    {catalog.data.services.map((s) => (
                      <button
                        key={s}
                        onClick={() => filter("service", s)}
                        aria-pressed={s === service}
                      >
                        <span>{s}</span>
                        <strong
                          className={
                            summary.data.health[s] === "healthy"
                              ? "passed"
                              : "unavailable"
                          }
                        >
                          {summary.data.health[s] ?? "Unknown"}
                        </strong>
                      </button>
                    ))}
                  </div>
                </section>
              )}
              {!["viewer", "demo"].includes(workspace.role) && (
                <Transfer
                  key={base + scope.toString() + service}
                  base={base}
                  scope={new URLSearchParams({
                    ...Object.fromEntries(scope),
                    service_id: service,
                  }).toString()}
                  run={run?.id}
                  application={env === "application"}
                  refresh={refresh}
                />
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
