import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { account, type Member, type Workspace } from "../../services/identity";
import { hosted } from "../../services/probes";
import {
  type Analytics,
  type Queue,
  type Incident,
  useIncidentRead,
  stamp,
  operator,
  issue,
  states,
  levels,
  label,
} from "./data";
import { IncidentDetail } from "./IncidentDetail";
import type { Run } from "../telemetry/data";
import "./incidents.css";

export default function Incidents({
  workspace,
  env,
  currentRun,
  services,
}: {
  workspace: Workspace;
  env: string;
  currentRun?: Pick<Run, "id" | "state"> | null;
  services: string[];
}) {
  const [params, setParams] = useSearchParams();
  const base =
    "/workspaces/" + workspace.id + "/environments/" + env + "/incidents";
  const canWrite = workspace.role !== "viewer";
  const page = Number(params.get("incOffset") || 0);
  const filters = new URLSearchParams({ offset: String(page) });
  for (const k of [
    "search",
    "status",
    "severity",
    "sort",
    "service",
    "owner",
  ]) {
    const v = params.get("inc_" + k);
    if (v) filters.set(k, v);
  }
  for (const k of ["since", "until"]) {
    const v = params.get("inc_" + k);
    if (v && /^\d{4}-\d{2}-\d{2}$/.test(v)) {
      const seconds = Date.parse(v + "T00:00:00Z") / 1000;
      if (Number.isFinite(seconds))
        filters.set(k, String(seconds + (k === "until" ? 86400 : 0)));
    }
  }
  const selected = params.get("incident");
  const queue = useIncidentRead<Queue>(base, "?" + filters, !selected);
  const metrics = useIncidentRead<Analytics>(base, "/analytics", !selected);
  const members = useIncidentRead<Member[]>(
    "/workspaces/" + workspace.id,
    "/members",
    workspace.role !== "demo",
  );
  function change(k: string, v: string) {
    const next = new URLSearchParams(params);
    if (k === "incident") {
      next.delete("job");
      if (!v) next.delete("desk");
    }
    if (k !== "incOffset" && k !== "incident") next.delete("incOffset");
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next);
  }
  const name = (id: string | null) =>
    members.data?.find((m) => m.id === id)?.display_name || operator(id);
  if (selected)
    return (
      <IncidentDetail
        key={selected}
        local={workspace.role !== "demo" && !hosted}
        {...{
          base,
          env,
          wid: workspace.id,
          id: selected,
          canWrite,
          members: members.data ?? [],
          name,
        }}
        back={() => change("incident", "")}
      />
    );
  return (
    <section className="inc-work">
      <div className="inc-head">
        <div>
          <h1>Incident command center</h1>
          <p>
            {env === "commerce"
              ? "Commerce simulator"
              : "Application environment"}{" "}
            · Last 90 days
          </p>
        </div>
        {canWrite && (
          <ManualCreate
            {...{ base, services }}
            open={(id) => change("incident", id)}
          />
        )}
      </div>
      {["investigate", "remediate"].includes(params.get("desk") ?? "") && (
        <p role="status">
          {params.get("desk") === "investigate"
            ? "Select an incident to investigate its evidence."
            : "Select a simulator incident to review remediation."}
        </p>
      )}
      {metrics.isError && (
        <p role="alert">
          Response analytics unavailable. {issue(metrics.error)}
        </p>
      )}
      {metrics.data && (
        <section className="inc-metrics" aria-label="Response analytics">
          {[
            [
              metrics.data.active,
              "Active incidents",
              metrics.data.total + " total",
            ],
            [metrics.data.reopened, "Reopened", "Distinct incidents"],
            ...[
              ["Mean acknowledgement", metrics.data.acknowledge],
              ["Mean resolution", metrics.data.resolve],
            ].map(([n, v]) => {
              const d = v as Analytics["resolve"];
              return [
                d.mean_seconds === null
                  ? "—"
                  : d.mean_seconds.toFixed(1) + " s",
                String(n),
                d.count + " completed · wall clock",
              ];
            }),
          ].map(([v, n, h]) => (
            <div key={n}>
              <span>{n}</span>
              <strong>{v}</strong>
              <small>{h}</small>
            </div>
          ))}
        </section>
      )}
      <section className="panel inc-panel">
        <h3>Incident queue</h3>
        <form
          className="inc-filters"
          key={filters.toString()}
          onSubmit={(e) => {
            e.preventDefault();
            const next = new URLSearchParams(params);
            for (const [k, v] of new FormData(e.currentTarget)) {
              if (v) next.set("inc_" + k, String(v));
              else next.delete("inc_" + k);
            }
            next.delete("incOffset");
            setParams(next);
          }}
        >
          <label>
            Find incident
            <input
              name="search"
              defaultValue={filters.get("search") ?? ""}
              placeholder="Reference or title"
              maxLength={80}
            />
          </label>
          {Object.entries({
            status: states,
            severity: levels,
            service: services,
            sort: ["newest", "oldest", "severity"],
          }).map(([k, opts]) => (
            <label key={k}>
              {label(k)}
              <select name={k} defaultValue={filters.get(k) ?? ""}>
                {k !== "sort" && <option value="">All</option>}
                {opts.map((o) => (
                  <option key={o} value={o}>
                    {label(o)}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <label>
            Assignee
            <select name="owner" defaultValue={filters.get("owner") ?? ""}>
              <option value="">All</option>
              {workspace.role === "demo" ? (
                <option value="demo">Demo operator</option>
              ) : (
                members.data?.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.display_name}
                  </option>
                ))
              )}
            </select>
          </label>
          <details>
            <summary>Created dates (UTC)</summary>
            <label>
              From
              <input
                type="date"
                name="since"
                defaultValue={params.get("inc_since") ?? ""}
              />
            </label>
            <label>
              Through
              <input
                type="date"
                name="until"
                defaultValue={params.get("inc_until") ?? ""}
              />
            </label>
          </details>
          <button>Apply filters</button>
          {Array.from(params.keys()).some((k) => k.startsWith("inc_")) && (
            <button
              type="button"
              onClick={() => {
                const p = new URLSearchParams(params);
                for (const k of Array.from(p.keys()))
                  if (k.startsWith("inc_") || k === "incOffset") p.delete(k);
                setParams(p);
              }}
            >
              Clear filters
            </button>
          )}
        </form>
        {queue.isPending ? (
          <p role="status">Loading incidents…</p>
        ) : queue.isError ? (
          <p role="alert">
            Queue unavailable. {issue(queue.error)}{" "}
            <button onClick={() => void queue.refetch()}>Retry</button>
          </p>
        ) : !queue.data.items.length ? (
          <p>No incidents match this queue.</p>
        ) : (
          <div className="inc-list">
            {queue.data.items.map((i) => (
              <article key={i.id}>
                <div>
                  <code>{i.reference}</code>
                  {i.run_id && currentRun && (
                    <small>
                      {i.run_id !== currentRun.id
                        ? "Earlier run"
                        : currentRun.state === "stopped"
                          ? "Stopped run"
                          : "Current run"}
                    </small>
                  )}
                  <button
                    className="inc-link"
                    onClick={() => change("incident", i.id)}
                  >
                    {i.title}
                  </button>
                  <small>{i.services.join(", ")}</small>
                </div>
                <div>
                  <strong className={"level-" + i.severity}>
                    {label(i.severity)}
                  </strong>
                  <span>{label(i.status)}</span>
                </div>
                <div>
                  <span>{name(i.owner)}</span>
                  <small>Created {stamp(i.created)}</small>
                  <small>
                    {Math.max(
                      0,
                      Math.floor(
                        ((i.resolved ?? Date.now() / 1000) - i.created) / 60,
                      ),
                    )}{" "}
                    min {i.resolved === null ? "open" : "to resolution"}
                  </small>
                </div>
              </article>
            ))}
          </div>
        )}
        <div className="inc-pages">
          {page > 0 && (
            <button
              onClick={() =>
                change("incOffset", String(Math.max(0, page - 20)))
              }
            >
              Previous incidents
            </button>
          )}
          {queue.data?.next_offset != null && (
            <button
              onClick={() =>
                change("incOffset", String(queue.data?.next_offset ?? page))
              }
            >
              More incidents
            </button>
          )}
        </div>
      </section>
    </section>
  );
}

function ManualCreate({
  base,
  services,
  open,
}: {
  base: string;
  services: string[];
  open: (id: string) => void;
}) {
  const [key, setKey] = useState(() => crypto.randomUUID());
  const create = useMutation({
    mutationFn: (body: Record<string, FormDataEntryValue>) =>
      account<Incident>(base, "POST", { ...body, request_key: key }),
    onSuccess: (i) => {
      open(i.id);
    },
  });
  return (
    <details className="inc-create">
      <summary>Create incident</summary>
      <form
        onChange={() => setKey(crypto.randomUUID())}
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate(Object.fromEntries(new FormData(e.currentTarget)));
        }}
      >
        <label>
          Title
          <input name="title" minLength={3} maxLength={120} required />
        </label>
        <label>
          Description
          <textarea name="description" minLength={4} maxLength={512} required />
        </label>
        <label>
          Affected service
          <select name="service">
            {services.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Initial severity
          <select name="severity" defaultValue="medium">
            {levels.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <button disabled={create.isPending || !services.length}>
          Save incident
        </button>
        {create.isError && <p role="alert">{issue(create.error)}</p>}
      </form>
    </details>
  );
}
