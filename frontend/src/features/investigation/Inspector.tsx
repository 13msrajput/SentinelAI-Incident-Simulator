import { type Candidate, type Group, type Snapshot, utc } from "./data";
function Hypothesis({
  candidate,
  version,
  inspect,
  openTrace,
}: {
  candidate: Candidate;
  version: string;
  inspect: (id: string) => void;
  openTrace: (id: string) => void;
}) {
  const s = candidate.signal;
  return (
    <div className="hypothesis">
      <h3>{candidate.service}</h3>
      <p>
        Evidence score <strong>{candidate.score.toFixed(2)}</strong> · {version}
      </p>
      <dl>
        <dt>First anomalous interval</dt>
        <dd>{utc(candidate.first * 1e6)}</dd>
        <dt>Detector / threshold</dt>
        <dd>
          {s.score.toFixed(3)} / {s.threshold.toFixed(3)}
        </dd>
        <dt>Mean latency / errors</dt>
        <dd>
          {s.latency_ms.toFixed(2)} ms / {s.error_pct.toFixed(1)}%
        </dd>
        <dt>Corroboration</dt>
        <dd>
          {s.span_error ? "Sampled operation failed" : "No error span"}
          {s.saturated ? " · local CPU or memory ≥90%" : ""}
        </dd>
      </dl>
      {Object.keys(candidate.paths).length > 0 && (
        <details>
          <summary>
            Paths to {Object.keys(candidate.paths).length} symptomatic callers
          </summary>
          <ul>
            {Object.entries(candidate.paths).map(([s, path]) => (
              <li key={s}>{path.join(" → ")}</li>
            ))}
          </ul>
        </details>
      )}
      {candidate.conflict.length > 0 && (
        <p>
          Failing dependencies offer another explanation:{" "}
          {candidate.conflict.join(", ")}.
        </p>
      )}
      {candidate.missing.map((m) => (
        <p key={m}>{m}.</p>
      ))}
      <div className="inv-tools">
        <button onClick={() => inspect(s.event_id)}>Source metric</button>
        {s.log_id && (
          <button onClick={() => inspect(s.log_id!)}>Error log</button>
        )}
        {s.trace && (
          <button onClick={() => openTrace(s.trace!)}>
            Open associated trace
          </button>
        )}
      </div>
    </div>
  );
}
export function Inspector({
  data,
  group,
  service,
  choose,
  chooseGroup,
  inspect,
  openTrace,
}: {
  data: Snapshot;
  group?: Group;
  service: string;
  choose: (s: string) => void;
  chooseGroup: (id: string) => void;
  inspect: (id: string) => void;
  openTrace: (id: string) => void;
}) {
  const selected = data.graph.nodes.find((n) => n.service === service);
  const candidate = group?.candidates.find((c) => c.service === service);
  return (
    <aside className="panel inv-inspector">
      <div className="panel-title">
        <h2>Component inspector</h2>
      </div>
      <h3>{service}</h3>
      <p>
        {selected?.kind ?? "Component"} · {selected?.state ?? "unknown"}
        {selected?.observed_us ? " at " + utc(selected.observed_us) : ""}
      </p>
      <h3>Correlated observations</h3>
      {group ? (
        <>
          <label>
            Investigation group
            <select
              value={group.key}
              onChange={(e) => chooseGroup(e.target.value)}
            >
              {data.groups.map((g) => (
                <option key={g.key} value={g.key}>
                  {utc(g.opened * 1e6)} · {g.services.join(", ")}
                </option>
              ))}
            </select>
          </label>
          <p>
            {group.count} detector hits · {group.state} ·{" "}
            {group.recovered
              ? "recovered " + utc(group.recovered * 1e6)
              : "recovery unobserved"}
          </p>
          {data.group_count > 20 && (
            <small>
              Showing the latest 20 groups. Narrow the window for earlier
              groups.
            </small>
          )}
          <h3>Candidate origins</h3>
          <ol className="rank-list">
            {group.candidates.map((c) => (
              <li key={c.service}>
                <button
                  onClick={() => choose(c.service)}
                  aria-pressed={service === c.service}
                >
                  <span>{c.service}</span>
                  <b>{c.score.toFixed(2)}</b>
                </button>
              </li>
            ))}
          </ol>
          {candidate && (
            <Hypothesis
              candidate={candidate}
              version={data.version}
              inspect={inspect}
              openTrace={openTrace}
            />
          )}
        </>
      ) : (
        <p>
          Insufficient evidence. No corroborated anomaly group in this window.
        </p>
      )}
    </aside>
  );
}
