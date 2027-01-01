import { Inspector } from "./Inspector";
import { TraceExplorer } from "./TraceExplorer";
import { useEffect } from "react";
import { useSearchParams } from "react-router";
import { Topology } from "./Topology";
import { Waterfall } from "./Waterfall";
import {
  type Evidence,
  type Impact,
  type Snapshot,
  type Trace,
  utc,
  useRead,
} from "./data";
import "./investigation.css";

export default function Investigation({
  wid,
  env,
  run,
  minutes,
  service,
  choose,
}: {
  wid: string;
  env: string;
  run?: string;
  minutes: string;
  service: string;
  choose: (s: string) => void;
}) {
  const [params, setParams] = useSearchParams();
  const base = "/workspaces/" + wid + "/investigation";
  const scope = new URLSearchParams({ environment_id: env, minutes });
  const rid = params.get("investigationRun") || run;
  if (rid && env === "commerce") scope.set("run_id", rid);
  const until = params.get("until");
  if (until) scope.set("until_us", until);
  const main = useRead<Snapshot>(base, "", scope.toString());
  const end = main.data?.graph.end_us;
  const locked = new URLSearchParams(scope);
  if (end) locked.set("until_us", String(end));
  const group =
    main.data?.groups.find((g) => g.key === params.get("group")) ??
    main.data?.groups[0];

  const isTrace = params.get("view") === "traces";
  const impact = useRead<Impact>(
    base,
    "/impact/" + service,
    locked.toString(),
    main.isSuccess && !isTrace,
  );
  const traceId = params.get("trace") ?? "",
    evidenceId = params.get("evidence") ?? "";
  const trace = useRead<Trace>(
    base,
    "/traces/" + traceId,
    locked.toString(),
    isTrace && !!traceId && !!end,
  );
  const evidence = useRead<Evidence>(
    base,
    "/evidence/" + evidenceId,
    locked.toString(),
    !!evidenceId && !!end,
  );
  function update(values: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(values)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next);
  }
  const openTrace = (id: string) =>
    update({
      view: "traces",
      trace: id,
      span: "",
      evidence: "",
      until: String(end),
    });
  const inspect = (id: string) => update({ evidence: id, until: String(end) });
  useEffect(() => {
    if (evidenceId && evidence.data)
      document.getElementById("source-evidence-heading")?.focus();
    else if (isTrace && trace.data)
      document.getElementById("waterfall-heading")?.focus();
  }, [evidenceId, evidence.data, isTrace, trace.data]);
  if (main.isPending) return <p role="status">Loading investigation…</p>;
  if (main.isError)
    return (
      <p role="alert">
        Investigation unavailable.{" "}
        <button onClick={() => void main.refetch()}>Retry investigation</button>
      </p>
    );
  const graph = main.data.graph;
  return (
    <div className="investigation">
      <div className="investigation-heading">
        <div>
          <h1>
            {isTrace ? "Distributed traces" : "Infrastructure investigation"}
          </h1>
          <p>
            {env === "commerce"
              ? "Commerce simulator"
              : "Application telemetry"}{" "}
            ·{" "}
            {end
              ? utc(graph.start_us) + " – " + utc(end)
              : "Awaiting observations"}
          </p>
        </div>
        {until && (
          <button
            onClick={() =>
              update({
                until: "",
                trace: "",
                group: "",
                evidence: "",
                investigationRun: "",
              })
            }
          >
            Return to latest window
          </button>
        )}
      </div>
      {evidenceId && (
        <section className="panel evidence-detail" aria-label="Source evidence">
          <div className="panel-title">
            <h2 tabIndex={-1} id="source-evidence-heading">
              Source evidence
            </h2>
            <button onClick={() => update({ evidence: "" })}>
              Close evidence
            </button>
          </div>
          {evidence.isPending ? (
            <p>Loading evidence…</p>
          ) : evidence.isError ? (
            <p role="alert">Evidence unavailable in this window.</p>
          ) : (
            <>
              <p>
                <strong>{evidence.data.service_id}</strong> ·{" "}
                {evidence.data.occurred_at}
              </p>
              <p>
                {evidence.data.payload.message ??
                  [
                    evidence.data.payload.name,
                    evidence.data.payload.value,
                    evidence.data.payload.unit,
                  ].join(" ")}
              </p>
              <code>{evidence.data.event_id}</code>
            </>
          )}
        </section>
      )}
      {!isTrace ? (
        <div className="investigation-grid">
          <Topology
            graph={graph}
            selected={service}
            choose={choose}
            impact={impact.data}
            leader={
              group?.state === "ranked"
                ? group.candidates[0]?.service
                : undefined
            }
          />
          <Inspector
            data={main.data}
            group={group}
            service={service}
            choose={choose}
            chooseGroup={(id) => update({ group: id, until: String(end) })}
            inspect={inspect}
            openTrace={openTrace}
          />
          <section className="panel blast-panel" aria-label="Blast radius">
            <div className="panel-title">
              <h2>Blast radius</h2>
              <strong>{service}</strong>
            </div>
            <p>
              Potential callers along reverse dependency paths. Latest health
              observations describe the selected window.
            </p>
            {impact.isError ? (
              <p role="alert">Impact unavailable.</p>
            ) : impact.isPending ? (
              <p>Loading impact…</p>
            ) : !Object.keys(impact.data.paths).length ? (
              <p>No reachable callers.</p>
            ) : (
              <div className="inv-table">
                <table>
                  <thead>
                    <tr>
                      <th>Exposed caller</th>
                      <th>Observed health</th>
                      <th>Propagation path</th>
                      <th>Depth</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(impact.data.paths).map(([s, path]) => (
                      <tr key={s}>
                        <td>
                          <button onClick={() => choose(s)}>{s}</button>
                        </td>
                        <td>{impact.data.states[s]}</td>
                        <td>{path.join(" → ")}</td>
                        <td>{path.length - 1}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : (
        <>
          <TraceExplorer
            base={base}
            scope={locked.toString()}
            graph={graph}
            openTrace={openTrace}
            ready={!traceId || trace.isSuccess || trace.isError}
            offset={Number(params.get("tracePage") || 0)}
            pageTo={(n) =>
              update({
                tracePage: n ? String(n) : "",
                until: end ? String(end) : "",
              })
            }
          />
          {traceId &&
            (trace.isPending ? (
              <p role="status">Loading trace…</p>
            ) : trace.isError ? (
              <p role="alert">Trace unavailable in this window.</p>
            ) : (
              <Waterfall
                key={traceId}
                trace={trace.data}
                spanId={params.get("span") ?? undefined}
                openEvidence={inspect}
              />
            ))}
        </>
      )}
    </div>
  );
}
