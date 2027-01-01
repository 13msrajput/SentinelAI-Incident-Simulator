import { useEffect, useRef, useState } from "react";
import { dialogFocus } from "../../components/dialogFocus";
import { createPortal } from "react-dom";
import { Link, useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Bell,
  BookOpen,
  Search,
  Settings2,
  X,
  ArrowUpRight,
} from "lucide-react";
import { incidentRead, issue, stamp, type Queue } from "../incidents/data";
import type { Workspace } from "../../services/identity";
import type { Catalog } from "./data";
import { useDetector } from "./Detection";

import { views } from "../../app/views";
type Route = Record<string, string>;
type Result = { label: string; group: string; route: Route };
type Card = {
  id: string;
  title: string;
  service: string;
  version: number;
  archived: boolean;
};
const topics = {
  incident: "New incident",
  resolution: "Resolved",
  reopened: "Reopened",
  approval: "Approval requested",
  investigation: "Investigation complete",
  drift: "Drift warning",
};
export type Notice = {
  kind: keyof typeof topics;
  source: string;
  incident: string;
  title: string;
  reference: string;
  severity: string;
  occurred: number;
};
export const noticeKey = (n: Notice) =>
  [n.incident, n.kind, n.source].join("/");
export function distinct(rows: Notice[]) {
  return [
    ...new Map(
      rows
        .slice()
        .reverse()
        .map((n) => [noticeKey(n), n]),
    ).values(),
  ]
    .sort((a, b) => b.occurred - a.occurred)
    .slice(0, 50);
}
const more: Result[] = [
  {
    group: "Response",
    label: "AI investigator",
    route: { view: "incidents", desk: "investigate" },
  },
  {
    group: "Response",
    label: "Remediation",
    route: { view: "incidents", desk: "remediate" },
  },
  {
    group: "Monitoring",
    label: "Application logs",
    route: { view: "monitor", section: "logs" },
  },
  ...Object.entries({
    live: "Risk & forecasts",
    models: "Model registry",
    performance: "Model performance",
    drift: "Drift monitoring",
  }).map(([panel, label]) => ({
    group: "Predictions",
    label,
    route: { view: "predictions", panel },
  })),
];
function useLookup<T>(base: string, path: string, enabled: boolean) {
  return useQuery({
    queryKey: ["workspace-tools", base, path],
    queryFn: ({ signal }) => incidentRead<T>(base, path, signal),
    enabled,
    refetchOnWindowFocus: false,
    staleTime: 0,
  });
}
type Props = {
  host: HTMLElement | null;
  workspace: Workspace;
  env: string;
  catalog: Catalog | undefined;
  drift: Notice[];
};
export function WorkspaceTools({
  host,
  workspace,
  env,
  catalog,
  drift,
}: Props) {
  const [params, setParams] = useSearchParams();
  const [mode, show] = useState<"search" | "activity" | "settings" | null>(
    null,
  );
  const [text, setText] = useState(""),
    [search, setSearch] = useState(""),
    [index, pick] = useState(0);
  const [read, mark] = useState<string[]>([]),
    [muted, mute] = useState<string[]>([]),
    [severity, filter] = useState("");
  const dialog = useRef<HTMLDialogElement>(null),
    input = useRef<HTMLInputElement>(null);
  const base = "/workspaces/" + workspace.id,
    scope = base + "/environments/" + env + "/incidents";
  const searching = mode === "search";
  const feed = useLookup<Notice[]>(scope, "/activity", true);
  const detector = useDetector(
    workspace.id,
    catalog?.run?.id,
    mode === "settings" && env === "commerce",
  );
  const queue = useLookup<Queue>(
    scope,
    "?search=" + encodeURIComponent(search),
    searching && !!search,
  );
  const books = useLookup<Card[]>(base, "/runbooks", searching);
  const notices = distinct([
    ...(feed.isSuccess ? feed.data : []),
    ...drift,
  ]).filter((n) => !muted.includes(n.kind));
  const unread = notices.filter((n) => !read.includes(noticeKey(n))).length;
  const filtered = notices.filter((n) => !severity || n.severity === severity);
  function openSearch() {
    setText("");
    setSearch("");
    pick(0);
    show("search");
  }
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        openSearch();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    if (mode) {
      if (!dialog.current?.open) dialog.current?.showModal();
      if (searching) input.current?.focus();
      else dialog.current?.querySelector("button")?.focus();
    } else dialog.current?.close();
  }, [mode, searching]);
  useEffect(() => {
    const t = setTimeout(() => setSearch(text.trim()), 250);
    return () => clearTimeout(t);
  }, [text]);
  function go(route: Route) {
    const next = new URLSearchParams(params);
    if (route.service) next.delete("cursor");
    for (const key of ["desk", "section", "book", "edition", "job"])
      next.delete(key);
    for (const [key, v] of Object.entries(route)) next.set(key, v);
    show(null);
    setParams(next);
  }
  const match = (value: string) =>
    value.toLowerCase().includes(text.trim().toLowerCase());
  const results: Result[] = [
    ...Object.entries(views).map(([view, label]) => ({
      group: "Page",
      label,
      route: { view },
    })),
    ...more,
    ...(catalog?.services ?? []).map((service) => ({
      group: "Service",
      label: service,
      route: { view: "monitor", service },
    })),
    ...(books.data ?? [])
      .filter((c) => !c.archived)
      .map((c) => ({
        group: "Runbook",
        label: c.title,
        route: { view: "runbooks", book: c.id, edition: String(c.version) },
      })),
  ].filter((r) => match(r.label));
  if (search === text.trim() && search)
    results.push(
      ...(queue.data?.items ?? []).map((i) => ({
        group: "Incident",
        label: i.reference + " · " + i.title,
        route: { view: "incidents", incident: i.id },
      })),
    );
  const selected = Math.min(index, Math.max(0, results.length - 1));
  useEffect(() => {
    if (searching)
      document
        .getElementById("match-" + selected)
        ?.scrollIntoView({ block: "nearest" });
  }, [selected, searching]);
  if (!host) return null;
  return createPortal(
    <>
      <button
        className="search"
        onClick={openSearch}
        aria-label="Search workspace"
        title="Search workspace (Ctrl K)"
      >
        <Search size={16} />
        <span>Search workspace</span>
        <kbd>Ctrl K</kbd>
      </button>
      <button
        className="icon-btn"
        title="Notifications"
        aria-label="Notifications"
        onClick={() => {
          show("activity");
          if (!feed.isFetching) void feed.refetch();
        }}
      >
        <Bell size={18} />
        {unread > 0 && <small>{unread}</small>}
      </button>
      <button
        className="icon-btn"
        title="Console settings"
        aria-label="Console settings"
        onClick={() => show("settings")}
      >
        <Settings2 size={18} />
      </button>
      <dialog
        ref={dialog}
        {...dialogFocus}
        className="tool-dialog"
        aria-labelledby="tool-label"
        onClose={() => show(null)}
      >
        <div className="modal-head">
          <h2 id="tool-label">
            {searching
              ? "Search workspace"
              : mode === "settings"
                ? "Console settings"
                : "Notifications"}
          </h2>
          <button
            className="icon-btn"
            aria-label="Close dialog"
            onClick={() => show(null)}
          >
            <X size={18} />
          </button>
        </div>
        {searching ? (
          <>
            <label className="search-input">
              <Search size={16} />
              <input
                ref={input}
                maxLength={80}
                role="combobox"
                aria-label="Search pages, services, incidents and runbooks"
                aria-controls="matches"
                aria-expanded="true"
                aria-activedescendant={
                  results.length ? "match-" + selected : undefined
                }
                placeholder="Page, service, incident or runbook"
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  pick(0);
                }}
                onKeyDown={(e) => {
                  if (!results.length) return;
                  if (["ArrowDown", "ArrowUp"].includes(e.key)) {
                    e.preventDefault();
                    pick(
                      (selected +
                        (e.key === "ArrowUp" ? -1 : 1) +
                        results.length) %
                        results.length,
                    );
                  }
                  if (e.key === "Enter") go(results[selected]!.route);
                }}
              />
            </label>
            <div
              className="matches"
              role="listbox"
              aria-label="Workspace results"
              id="matches"
            >
              {results.map(({ group, label, route }, i) => (
                <button
                  key={JSON.stringify(route)}
                  type="button"
                  role="option"
                  aria-selected={i === selected}
                  id={"match-" + i}
                  tabIndex={-1}
                  className={"result " + (i === selected ? "active" : "")}
                  onClick={() => go(route)}
                >
                  {group === "Runbook" ? (
                    <BookOpen size={16} />
                  ) : (
                    <Activity size={16} />
                  )}
                  {label}
                  <small>{group}</small>
                </button>
              ))}
            </div>
            {queue.isFetching || books.isFetching || text.trim() !== search ? (
              <p role="status">Searching…</p>
            ) : (
              !results.length && (
                <p>No matches. Try a service name or incident reference.</p>
              )
            )}
            {(books.isError || queue.isError) && (
              <p role="alert">
                Some results are unavailable.{" "}
                {issue(books.error ?? queue.error)}
              </p>
            )}
          </>
        ) : mode === "settings" ? (
          <>
            <p>
              <strong>{workspace.name}</strong> · {workspace.role}
            </p>
            <Link to={"/auth/workspace?w=" + workspace.id}>
              Workspace and session <ArrowUpRight size={14} />
            </Link>
            {workspace.role !== "demo" && (
              <p>
                <Link to={"/auth/profile?w=" + workspace.id}>
                  Profile and account security
                </Link>
              </p>
            )}
            <fieldset>
              <legend>Notifications for this workspace session</legend>
              {Object.entries(topics).map(([k, v]) => (
                <label key={k}>
                  <input
                    type="checkbox"
                    checked={!muted.includes(k)}
                    onChange={() =>
                      mute((m) =>
                        m.includes(k) ? m.filter((x) => x !== k) : [...m, k],
                      )
                    }
                  />
                  {v}
                </label>
              ))}
            </fieldset>
            <p>
              {env === "commerce"
                ? "Commerce simulator"
                : "Ingested application"}{" "}
              · {catalog?.services.length ?? "—"} services
            </p>
            {env === "commerce" && (
              <p>
                Detection threshold ·{" "}
                {detector.isSuccess && detector.data.available
                  ? detector.data.threshold + " · " + detector.data.version
                  : detector.isPending
                    ? "Checking…"
                    : "Unavailable"}
              </p>
            )}
            <p>
              Model thresholds and seven-day telemetry retention are fixed for
              this installation.
            </p>
            {catalog?.capacity && (
              <p>
                {catalog.capacity.remaining.toLocaleString()} event slots
                available in this workspace.
              </p>
            )}
            <p>
              Use the sun or moon in the toolbar to save your theme on this
              device.
            </p>
          </>
        ) : (
          mode === "activity" && (
            <>
              <div className="notice-tools">
                <label>
                  Severity{" "}
                  <select
                    value={severity}
                    onChange={(e) => filter(e.target.value)}
                  >
                    <option value="">All</option>
                    {["critical", "high", "medium", "low", "warning"].map(
                      (s) => (
                        <option key={s}>{s}</option>
                      ),
                    )}
                  </select>
                </label>
                <button
                  onClick={() =>
                    mark(
                      [...new Set([...read, ...filtered.map(noticeKey)])].slice(
                        -100,
                      ),
                    )
                  }
                >
                  Mark visible read
                </button>
                <button
                  disabled={feed.isFetching}
                  onClick={() => void feed.refetch()}
                >
                  Refresh
                </button>
              </div>
              <p>
                Latest 50 · {env} · Current severity · Read state lasts for this
                workspace session. Report times show when requested.
              </p>
              {feed.isError ? (
                <p role="alert">{issue(feed.error)}</p>
              ) : feed.isPending ? (
                <p role="status">Reading activity…</p>
              ) : filtered.length === 0 ? (
                <p>No matching notifications.</p>
              ) : (
                <div className="matches">
                  {filtered.map((n) => {
                    const key = noticeKey(n),
                      seen = read.includes(key);
                    return (
                      <article key={key}>
                        <button
                          className="notice-entry"
                          onClick={() => {
                            mark((r) =>
                              [...r.filter((k) => k !== key), key].slice(-100),
                            );
                            if (n.kind === "drift")
                              go({
                                view: "predictions",
                                panel: "drift",
                                service: n.reference,
                              });
                            else
                              go({
                                view: "incidents",
                                incident: n.incident,
                                ...(n.kind === "approval"
                                  ? { desk: "remediate" }
                                  : n.kind === "investigation"
                                    ? { desk: "investigate", job: n.source }
                                    : {}),
                              });
                          }}
                        >
                          <strong>
                            {!seen && "Unread · "}
                            {topics[n.kind]}
                          </strong>
                          <span>
                            {n.reference} · {n.title}
                          </span>
                          <small>
                            {n.severity} · {stamp(n.occurred)}
                          </small>
                        </button>
                        <button
                          onClick={() =>
                            mark((r) =>
                              seen
                                ? r.filter((k) => k !== key)
                                : [...r, key].slice(-100),
                            )
                          }
                        >
                          {seen ? "Mark unread" : "Mark read"}
                        </button>
                      </article>
                    );
                  })}
                </div>
              )}
              <button
                className="notice-settings"
                onClick={() => show("settings")}
              >
                Notification preferences
              </button>
            </>
          )
        )}
      </dialog>
    </>,
    host,
  );
}
