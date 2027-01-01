import { useState } from "react";
import { useSearchParams } from "react-router";
import { type Graph, type TracePage, ms, utc, useRead } from "./data";
export function TraceExplorer({
  base,
  scope,
  graph,
  openTrace,
  ready,
  offset,
  pageTo,
}: {
  base: string;
  scope: string;
  graph: Graph;
  openTrace: (id: string) => void;
  ready: boolean;
  offset: number;
  pageTo: (offset: number) => void;
}) {
  const [params, setParams] = useSearchParams();
  const traceService = params.get("traceService") ?? "",
    status = params.get("traceStatus") ?? "",
    min = params.get("minMs") ?? "0",
    searchId = params.get("traceSearch") ?? "";
  const [draft, setDraft] = useState(searchId);
  function change(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    next.delete("tracePage");
    setParams(next, { replace: true });
  }
  const lookup = new URLSearchParams(scope);
  if (searchId) lookup.set("trace_id", searchId);
  if (status) lookup.set("status", status);
  if (traceService) lookup.set("service_id", traceService);
  lookup.set("min_ms", min || "0");
  lookup.set("offset", String(offset));
  const list = useRead<TracePage>(base, "/traces", lookup.toString(), ready);
  return (
    <section className="panel trace-search" aria-label="Trace explorer">
      <div className="panel-title">
        <h2>Trace explorer</h2>
      </div>
      <form
        className="inv-tools"
        onSubmit={(e) => {
          e.preventDefault();
          change("traceSearch", draft.trim());
        }}
      >
        <label>
          Trace identifier
          <input
            value={draft}
            maxLength={32}
            pattern="([a-f0-9]{32})?"
            onChange={(e) => setDraft(e.target.value)}
            placeholder="32-character trace ID"
          />
        </label>
        <label>
          Span service
          <select
            value={traceService}
            onChange={(e) => {
              change("traceService", e.target.value);
            }}
          >
            <option value="">All services</option>
            {graph.nodes.map((n) => (
              <option key={n.service}>{n.service}</option>
            ))}
          </select>
        </label>
        <label>
          Span status
          <select
            value={status}
            onChange={(e) => {
              change("traceStatus", e.target.value);
            }}
          >
            <option value="">All statuses</option>
            {["ok", "error", "unset"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Minimum duration (ms)
          <input
            type="number"
            min="0"
            max="300000"
            value={min}
            onChange={(e) => {
              change("minMs", e.target.value);
            }}
          />
        </label>
        <button>Find traces</button>
      </form>
      {list.isError ? (
        <p role="alert">Trace search unavailable.</p>
      ) : list.isPending ? (
        <p>Waiting for traces…</p>
      ) : !list.data.items.length ? (
        <p>No matching traces.</p>
      ) : (
        <>
          <div className="inv-table">
            <table>
              <thead>
                <tr>
                  <th>Trace</th>
                  <th>Start (UTC)</th>
                  <th>Elapsed</th>
                  <th>Spans</th>
                  <th>Errors</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((t) => (
                  <tr key={t.trace_id}>
                    <td>
                      <button onClick={() => openTrace(t.trace_id)}>
                        {t.trace_id.slice(0, 12)}…
                      </button>
                    </td>
                    <td>{utc(t.start_us)}</td>
                    <td>{ms(t.duration_us)}</td>
                    <td>{t.spans}</td>
                    <td>{t.errors}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="inv-tools">
            {offset > 0 && (
              <button onClick={() => pageTo(Math.max(0, offset - 20))}>
                Previous traces
              </button>
            )}
            {list.data.next_offset !== null && (
              <button
                onClick={() => {
                  pageTo(list.data.next_offset!);
                }}
              >
                Next traces
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
