import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { account } from "../../services/identity";
import { issue, stamp, incidentRead } from "../incidents/data";
import "./knowledge.css";

type Job = {
  id: string;
  revision: number;
  snapshot: number | null;
  state: string;
  created: number;
  requested: string;
};
type Claim = { section: string; text: string; citation: string };
type Source = { title: string; fields: Record<string, unknown> };
export type Report = {
  revision: number;
  snapshot: number | null;
  mode: string;
  model: string | null;
  model_digest: string | null;
  prompt_version?: string | null;
  provider_status: string;
  retrieval: string;
  generator: string;
  claims: Claim[];
  sources: Record<string, Source>;
  highlights: number[];
  gaps: string[];
  duration_ms: Record<string, number>;
  usage: Record<string, number>;
};
type Result = Job & { report: Report | null };

function useInvestigationRead<T>(base: string, path: string, enabled = true) {
  return useQuery({
    queryKey: ["investigations", base, path],
    enabled,
    queryFn: ({ signal }) => incidentRead<T>(base, path, signal),
    refetchOnWindowFocus: false,
    staleTime: 1000,
  });
}

export function Investigator({
  initialJob,
  base,
  revision,
  snapshot,
  canWrite,
  local,
}: {
  initialJob?: string | null;
  base: string;
  revision: number;
  snapshot: number | null;
  canWrite: boolean;
  local: boolean;
}) {
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [mode, setMode] = useState("deterministic");
  const [snap, setSnap] = useState(snapshot?.toString() ?? "");
  const [id, select] = useState(
    initialJob && /^[\da-f-]{36}$/i.test(initialJob) ? initialJob : "",
  );
  const cache = useQueryClient();
  const history = useInvestigationRead<Job[]>(base, "");
  const result = useInvestigationRead<Result>(base, "/" + id, !!id);
  async function remember(j: Job | Result) {
    if (j.state === "complete")
      void cache.invalidateQueries({
        queryKey: [
          "workspace-tools",
          base.split("/incidents/")[0] + "/incidents",
          "/activity",
        ],
      });
    const historyKey = ["investigations", base, ""];
    const detailKey = ["investigations", base, "/" + j.id];
    await Promise.all(
      [historyKey, detailKey].map((queryKey) =>
        cache.cancelQueries({ queryKey, exact: true }),
      ),
    );
    if (cache.getQueryState(historyKey)?.status === "success") {
      const { id, created, revision, snapshot, requested, state } = j;
      const entry = { id, created, revision, snapshot, requested, state };
      cache.setQueryData<Job[]>(
        historyKey,
        (old) =>
          old &&
          [entry, ...old.filter((x) => x.id !== id)].sort(
            (a, b) => b.created - a.created || a.id.localeCompare(b.id),
          ),
      );
    }
    if ("report" in j || j.state !== "complete") {
      cache.setQueryData<Result>(detailKey, {
        ...j,
        report: "report" in j ? j.report : null,
      });
    } else if (!cache.getQueryData<Result>(detailKey)?.report) {
      // A replayed start or cancel can return completed metadata without the report.
      await cache.invalidateQueries({ queryKey: detailKey, exact: true });
    }
  }
  const prepare = useMutation({
    mutationFn: () =>
      account<Job>(base, "POST", {
        id: key,
        revision,
        snapshot: snap ? Number(snap) : null,
        mode,
      }),
    onSuccess: async (j) => {
      await remember(j);
      select(j.id);
      setKey(crypto.randomUUID());
    },
  });
  const finish = useMutation({
    mutationFn: () => account<Result>(base + "/" + id + "/finish", "POST"),
    onSuccess: remember,
  });
  const cancel = useMutation({
    mutationFn: () => account<Job>(base + "/" + id + "/cancel", "POST"),
    onSuccess: remember,
  });
  const busy = prepare.isPending || finish.isPending || cancel.isPending;
  const job = result.isError ? undefined : result.data;
  function clearErrors() {
    prepare.reset();
    finish.reset();
    cancel.reset();
  }
  return (
    <section className="panel inc-panel kb" aria-label="AI investigation">
      <div>
        <h2>AI investigation</h2>
        <p>Review findings against saved incident evidence.</p>
      </div>
      {canWrite && (
        <form
          className="inc-filters"
          onSubmit={(e) => {
            e.preventDefault();
            finish.reset();
            cancel.reset();
            prepare.mutate();
          }}
        >
          <label>
            Evidence snapshot revision
            <input
              type="number"
              min={1}
              max={revision}
              disabled={busy}
              value={snap}
              placeholder="Latest available"
              onChange={(e) => {
                setSnap(e.target.value);
                clearErrors();
                setKey(crypto.randomUUID());
              }}
            />
          </label>
          <label>
            Generation mode
            <select
              value={mode}
              disabled={busy}
              onChange={(e) => {
                setMode(e.target.value);
                clearErrors();
                setKey(crypto.randomUUID());
              }}
            >
              <option value="deterministic">
                Deterministic evidence report
              </option>
              {local && (
                <option value="local_llm">Local Ollama with fallback</option>
              )}
            </select>
          </label>
          <button
            disabled={
              busy ||
              history.isPending ||
              ["prepared", "generating"].includes(job?.state ?? "")
            }
          >
            Start investigation
          </button>
        </form>
      )}
      {prepare.isPending && (
        <p role="status">Collecting evidence and retrieving passages…</p>
      )}
      {history.isPending ? (
        <p role="status">Loading investigations…</p>
      ) : history.isError ? (
        <p role="alert">
          Investigation history could not be loaded. {issue(history.error)}{" "}
          <button onClick={() => void history.refetch()}>Retry history</button>
        </p>
      ) : history.data.length > 0 ? (
        <label>
          Investigation history
          <select
            value={id}
            disabled={busy}
            onChange={(e) => {
              clearErrors();
              select(e.target.value);
            }}
          >
            <option value="">Select a report</option>
            {history.data.map((j) => (
              <option key={j.id} value={j.id}>
                {stamp(j.created)} · r{j.revision} · {j.state} ·{" "}
                {j.id.slice(0, 6)}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <p>No investigations recorded.</p>
      )}
      {!history.isError && !history.isPending && (
        <button
          disabled={busy || history.isFetching}
          onClick={() => void history.refetch()}
        >
          Refresh history
        </button>
      )}
      {id && result.isPending && <p role="status">Loading investigation…</p>}
      {job && (
        <>
          <p role="status">
            {finish.isPending
              ? "Generating report…"
              : job.state === "prepared"
                ? "Evidence collected. Ready to generate."
                : "Investigation " + job.state}{" "}
            · Incident r{job.revision}
          </p>
          {["prepared", "generating"].includes(job.state) && (
            <div className="inc-links">
              <button
                disabled={busy || result.isFetching}
                onClick={() => void result.refetch()}
              >
                Refresh investigation
              </button>
              {canWrite && (
                <>
                  <button
                    disabled={finish.isPending || job.state === "generating"}
                    onClick={() => finish.mutate()}
                  >
                    Generate report
                  </button>
                  <button
                    disabled={cancel.isPending}
                    onClick={() => cancel.mutate()}
                  >
                    Cancel investigation
                  </button>
                </>
              )}
            </div>
          )}
          {job.report && <ReportView key={job.id} report={job.report} />}
        </>
      )}
      {id && result.isError && (
        <p role="alert">
          The saved investigation could not be loaded. {issue(result.error)}{" "}
          <button onClick={() => void result.refetch()}>
            Retry investigation
          </button>
        </p>
      )}
      {prepare.error && (
        <p role="alert">Investigation start failed. {issue(prepare.error)}</p>
      )}
      {finish.error && (
        <p role="alert">Generation request failed. {issue(finish.error)}</p>
      )}
      {cancel.error && (
        <p role="alert">Cancellation request failed. {issue(cancel.error)}</p>
      )}
    </section>
  );
}

function sourceTime(us: number) {
  const date = new Date(Math.floor(us / 1000));
  return (
    date.toISOString().slice(0, 19).replace("T", " ") +
    "." +
    String(us % 1000000).padStart(6, "0") +
    " UTC"
  );
}
function sourceValue(key: string, value: unknown): string {
  if (value == null) return "Unavailable";
  if (typeof value === "number") {
    if (key === "first_tick" || key === "at") return stamp(value);
    if (["start_us", "end_us", "occurred_us"].includes(key))
      return sourceTime(value);
    if (key === "received_at") return stamp(value);
  }
  if (
    key === "occurred_at" &&
    typeof value === "string" &&
    Number.isFinite(Date.parse(value))
  ) {
    return value.replace(/(Z|\+00:00)$/, " UTC");
  }
  if (
    Array.isArray(value) &&
    value.length <= 3 &&
    value.every((x) => typeof x === "string")
  )
    return value.join(", ") || "None";
  if (Array.isArray(value) && key === "recovery_samples") {
    return (
      value
        .map(
          (s) =>
            s.service +
            " · observed " +
            sourceTime(s.occurred_us) +
            " · received " +
            stamp(s.received_at),
        )
        .join("\n") || "No healthy samples captured"
    );
  }
  if (key === "payload" && typeof value === "object") {
    return Object.entries(value)
      .map(
        ([name, v]) => name.replaceAll("_", " ") + " · " + sourceValue(name, v),
      )
      .join("\n");
  }
  if (
    typeof value === "object" &&
    ["health", "paths", "potential_paths"].includes(key)
  )
    return (
      Object.entries(value)
        .map(
          ([name, v]) =>
            name + " · " + (Array.isArray(v) ? v.join(" → ") : String(v)),
        )
        .join("\n") || "None"
    );
  if (typeof value === "object") {
    const count = Object.keys(value).length;
    return count + (count === 1 ? " entry" : " entries");
  }
  return String(value);
}

export function ReportView({ report: r }: { report: Report }) {
  const [claim, setClaim] = useState<Claim | null>(null);
  const active = claim && r.sources[claim.citation];
  const opener = useRef<HTMLButtonElement>(null);
  const inspector = useRef<HTMLElement>(null);
  function finding(c: Claim, n: number) {
    return (
      <li key={n}>
        <span>
          {r.highlights.includes(r.claims.indexOf(c)) && (
            <strong className="highlight">Key finding · </strong>
          )}
          {c.text}
        </span>
        <button
          aria-label={"Inspect source for " + c.text}
          className="inc-link"
          onClick={(event) => {
            opener.current = event.currentTarget;
            setClaim(c);
            requestAnimationFrame(() => inspector.current?.focus());
          }}
        >
          Inspect source
        </button>
      </li>
    );
  }
  return (
    <div className="kb-report">
      <header>
        <small>Investigation report · r{r.revision}</small>
        <h3>Incident briefing</h3>
        <p>
          {r.mode === "local_llm"
            ? "Local model-assisted briefing"
            : "Deterministic evidence report"}{" "}
          · {r.provider_status}
        </p>
      </header>
      <ol className="kb-findings">
        {r.claims.map(
          (c, n) => c.section === "Executive summary" && finding(c, n),
        )}
      </ol>
      {claim && active && (
        <aside
          key={claim.citation}
          ref={inspector}
          className="kb-source"
          tabIndex={-1}
          aria-label="Cited evidence"
        >
          <h4>{active.title}</h4>
          <code>{claim.citation}</code>
          <p>{claim.text}</p>
          <dl>
            {Object.entries(active.fields).map(([key, value]) => (
              <div key={key}>
                <dt>{key.replaceAll("_", " ")}</dt>
                <dd
                  data-long={
                    typeof value === "object" ||
                    (typeof value === "string" && value.length > 50)
                  }
                >
                  {sourceValue(key, value)}
                </dd>
              </div>
            ))}
          </dl>
          <details>
            <summary>Raw source JSON</summary>
            <pre tabIndex={0} aria-label="Raw cited evidence">
              {JSON.stringify({ citation: claim.citation, ...active }, null, 2)}
            </pre>
          </details>
          <button
            className="inc-link"
            onClick={() => {
              setClaim(null);
              opener.current?.focus();
            }}
          >
            Close source
          </button>
        </aside>
      )}
      {Array.from(new Set(r.claims.map((c) => c.section)))
        .filter((s) => s !== "Executive summary")
        .map((section) => (
          <section key={section}>
            <h4>{section}</h4>
            <ol className="kb-findings">
              {r.claims.filter((c) => c.section === section).map(finding)}
            </ol>
          </section>
        ))}
      <section>
        <h4>Missing evidence and uncertainty</h4>
        <ul>
          {r.gaps.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      </section>
      <details>
        <summary>Generation provenance</summary>
        <p>
          {r.generator} · {r.retrieval} · {r.model ?? "Offline generator"}
        </p>
        {r.model_digest && <code>{r.model_digest}</code>}
        {r.prompt_version && <p>Prompt · {r.prompt_version}</p>}
        <p>
          {Object.entries(r.duration_ms)
            .map(([k, v]) => k + " " + v + " ms")
            .join(" · ")}
        </p>
        {Object.entries(r.usage).map(([k, v]) => (
          <p key={k}>
            {k} · {v}
          </p>
        ))}
      </details>
    </div>
  );
}
