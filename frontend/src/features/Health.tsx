import { dialogFocus } from "../components/dialogFocus";
import {
  Activity,
  ArrowRight,
  Boxes,
  Check,
  ChevronRight,
  CircleAlert,
  ClipboardList,
  Database,
  Layers3,
  Monitor,
  Network,
  Radio,
  Server,
} from "lucide-react";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router";
import { Empty, Indicator } from "../components/Feedback";
import {
  base,
  clock,
  hosted,
  probes,
  verdict,
  type Run,
} from "../services/probes";

const narrowScreen = () => window.matchMedia?.("(max-width: 1279px)");
function observeWidth(notify: () => void) {
  const media = narrowScreen();
  media?.addEventListener("change", notify);
  return () => media?.removeEventListener("change", notify);
}

export function Health({ run }: { run?: Run }) {
  const [params, setParams] = useSearchParams();
  const selected =
    probes.find((p) => p.key === params.get("probe")) || probes[0];
  const detail = run?.results.find((r) => r.key === selected.key);
  const ok = run?.results.filter((r) => r.state === "passed").length;
  const good = ok === 2;
  const StateIcon = good ? Check : run ? CircleAlert : Activity;
  const narrow = useSyncExternalStore(
    observeWidth,
    () => narrowScreen()?.matches ?? false,
  );
  const drawer = useRef<HTMLDialogElement>(null);
  const inspect = narrow && params.get("probe") === selected.key;
  useEffect(() => {
    if (inspect && !drawer.current?.open) drawer.current?.showModal();
    else if (!inspect) drawer.current?.close();
  }, [inspect]);
  const inspector = (
    <>
      {" "}
      <div className="panel-title">
        <Boxes size={17} />
        <h2>Probe details</h2>
      </div>
      <div className="inside">
        <span className="eyebrow">Selected probe</span>
        <h3>{selected.name}</h3>
        <p>{selected.description}</p>
        <div className="endpoint">
          <b>GET</b>
          <code>
            {base}/{selected.key}
          </code>
        </div>
        <dl>
          <dt>Result</dt>
          <dd>
            <Indicator state={detail?.state} />
          </dd>
          <dt>HTTP status</dt>
          <dd>{detail?.status ?? "—"}</dd>
          <dt>Round trip</dt>
          <dd>{detail ? detail.duration + " ms" : "—"}</dd>
          <dt>Checked at</dt>
          <dd>{detail ? clock(detail.time) : "—"}</dd>
        </dl>
        <div className="request">
          <span className="eyebrow">Request ID</span>
          <code>{detail ? (detail.id ?? "Unavailable") : "Pending"}</code>
        </div>
        {detail && detail.state !== "passed" && (
          <p className="advice">
            {detail.state === "failed"
              ? "Check the database migration, then run the checks again."
              : hosted
                ? "The demo may be waking up. Wait about a minute, then run the checks again."
                : "Confirm the local API is running, then run the checks again."}
          </p>
        )}
      </div>
    </>
  );
  return (
    <>
      <section className="summary" aria-label="Check summary">
        <div className="summary-text">
          <span className="eyebrow">
            <span className={"dot " + (good ? "positive" : "")} />
            Latest result
          </span>
          <h2 aria-live="polite">{verdict(run)}</h2>
          <p>
            {run
              ? ok + " of 2 foundation checks passed."
              : "Waiting for both probe responses."}
          </p>
        </div>
        <div className={"seal " + (good ? "passed" : "")}>
          <StateIcon size={26} />
        </div>
      </section>
      <div className="content-grid">
        <div className="primary">
          <section className="panel">
            <div className="panel-title">
              <Network size={17} />
              <h2>Connection path</h2>
            </div>
            <div className="diagram">
              <div className="node">
                <span>
                  <Monitor />
                </span>
                <strong>Browser</strong>
                <small>This client</small>
              </div>
              <div className="wire">
                <ArrowRight size={14} />
              </div>
              <div className={"node " + (run?.results[0]?.state || "")}>
                <span>
                  <Server />
                </span>
                <strong>API</strong>
                <small>FastAPI</small>
              </div>
              <div className="wire">
                <ArrowRight size={14} />
              </div>
              <div className={"node " + (run?.results[1]?.state || "")}>
                <span>
                  <Database />
                </span>
                <strong>Storage</strong>
                <small>{probes[1].target}</small>
              </div>
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <ClipboardList size={17} />
              <h2>Foundation checks</h2>
              <span className="count">2</span>
            </div>
            <div className="check-labels" aria-hidden="true">
              <span>Probe</span>
              <span>Result</span>
              <span>Round trip</span>
            </div>
            {probes.map((p, i) => {
              const result = run?.results[i];
              const Icon = i === 0 ? Radio : Layers3;
              return (
                <button
                  className={
                    "check-row " + (selected.key === p.key ? "selected" : "")
                  }
                  key={p.key}
                  aria-pressed={selected.key === p.key}
                  onClick={() => setParams({ probe: p.key })}
                >
                  <span className="check-name">
                    <Icon size={18} />
                    <span>
                      <strong>{p.name}</strong>
                      <code>/api/v1/{p.key}</code>
                    </span>
                  </span>
                  <Indicator state={result?.state} />
                  <span className="duration">
                    {result ? result.duration + " ms" : "—"}
                    <ChevronRight size={14} />
                  </span>
                </button>
              );
            })}
          </section>
        </div>
        {narrow ? (
          <dialog
            ref={drawer}
            {...dialogFocus}
            className="probe-drawer"
            aria-label="Selected probe details"
            onCancel={(event) => {
              event.preventDefault();
              setParams({});
            }}
          >
            <button className="back-button" onClick={() => setParams({})}>
              Back to checks
            </button>
            {inspector}
          </dialog>
        ) : (
          <aside
            className="panel inspector"
            aria-label="Selected probe details"
          >
            {inspector}
          </aside>
        )}
      </div>
    </>
  );
}

export function History({ runs }: { runs: Run[] }) {
  return (
    <section className="panel">
      <div className="panel-title">
        <Activity size={17} />
        <h2>Recent runs</h2>
        <span className="count">{runs.length}</span>
      </div>
      {runs.length === 0 ? (
        <Empty title="No completed runs">
          Run the foundation checks to record a result.
        </Empty>
      ) : (
        <div className="history-list">
          {runs.map((r) => (
            <details key={r.time}>
              <summary>
                <time>{clock(r.time)}</time>
                <strong>{verdict(r)}</strong>
                <span>
                  {r.results.filter((x) => x.state === "passed").length}/2
                  passed <ChevronRight size={14} />
                </span>
              </summary>
              {r.results.map((result) => (
                <div key={result.key}>
                  <strong>
                    {probes.find((p) => p.key === result.key)?.name}
                  </strong>
                  <Indicator state={result.state} />
                  <code>
                    {result.status ? "HTTP " + result.status : "No response"} ·{" "}
                    {result.duration} ms
                  </code>
                </div>
              ))}
            </details>
          ))}
        </div>
      )}
    </section>
  );
}
