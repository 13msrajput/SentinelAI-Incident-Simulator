import { useState } from "react";
import { ChevronDown, BookOpen, CheckCircle2, FileCheck2 } from "lucide-react";
import {
  type Position,
  type Scenario,
  type Claim,
  label,
  pct,
  models,
  manifest,
  clock,
  bad,
} from "./data";

function detail(v: unknown): string {
  if (Array.isArray(v)) return v.length ? v.map(detail).join(" → ") : "None";
  if (v && typeof v === "object")
    return Object.entries(v)
      .map(([key, field]) => key + " · " + detail(field))
      .join("\n");
  return String(v);
}
function Citation({ claim, n }: { claim: Claim; n: number }) {
  return (
    <details className="citation">
      <summary>
        <span>
          <small>{claim.section}</small>
          {claim.text}
        </span>
        <span className="source">
          <BookOpen size={15} /> [{n}] <ChevronDown size={14} />
        </span>
      </summary>
      <div className="inset">
        <strong>{claim.title}</strong>
        <dl>
          {Object.entries(claim.fields).map(([field, v]) => (
            <div key={field}>
              <dt>{label(field)}</dt>
              <dd>{detail(v)}</dd>
            </div>
          ))}
        </dl>
      </div>
    </details>
  );
}
export function Investigation({ run }: { run: Scenario }) {
  const { report } = run;
  const [filter, setFilter] = useState("All sections");
  return (
    <div className="split">
      <section className="panel">
        <header>
          <h2>AI investigation</h2>
          <span className="tag">
            Snapshot r{report.snapshot} · {clock(run.review)}
          </span>
        </header>
        <p>
          Recorded before remediation. The offline {report.mode} generator{" "}
          <code>{report.generator}</code> used <code>{report.retrieval}</code>{" "}
          retrieval. Expand a claim to inspect its source.
        </p>
        <label className="row">
          Evidence{" "}
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            {[
              "All sections",
              ...new Set(report.claims.map((c) => c.section)),
            ].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        {report.claims.map((c, n) =>
          filter === "All sections" || c.section === filter ? (
            <Citation key={n} claim={c} n={n + 1} />
          ) : null,
        )}
      </section>
      <div className="stack">
        <section className="panel">
          <h2>Ranked hypotheses</h2>
          <p>
            Ordinal scores from the incident snapshot. An origin remains a
            hypothesis.
          </p>
          {run.ranking.map((r, n) => (
            <div key={r.service} className="item">
              <strong>
                {n + 1}. {r.service}
              </strong>
              <code>{r.score}</code>
              {!!r.conflict.length && (
                <p>Also depends on {r.conflict.join(", ")}.</p>
              )}
              {!!r.missing.length && <p>Missing {r.missing.join(", ")}.</p>}
            </div>
          ))}
        </section>
        <section className="panel">
          <h2>Uncertainty</h2>
          {report.gaps.map((g) => (
            <p key={g}>{g}</p>
          ))}
        </section>
      </div>
    </div>
  );
}

export function Predictions({ run, i, frame, seek }: Position) {
  const detector = models.detector.evaluation;
  return (
    <>
      <div className="split">
        <section className="panel">
          <header>
            <h2>Latency outlook</h2>
            <span className="tag">
              {models.outlook.find((m) => m.status === "active")!.version} ·{" "}
              {clock(i)}
            </span>
          </header>
          <p>
            {run.service} · {frame.latency.toFixed(2)} ms observed. The
            comparison uses later recorded samples when available.
          </p>
          {frame.predictionStatus !== "scored" ? (
            <div className="inset">Insufficient history for this interval.</div>
          ) : (
            <>
              <div className="comparison label">
                <span>Horizon</span>
                <span>Predicted</span>
                <span>Observed</span>
                <span>Difference¹</span>
              </div>
              {[1, 2].map((k) => {
                const observed = run.samples[i + k]?.latency,
                  f = frame.forecast[k * run.cadence]!;
                return (
                  <div className="comparison" key={k}>
                    <span>+{k * 5} s</span>
                    <code>{f.toFixed(2)} ms</code>
                    {observed == null ? (
                      <>
                        <span>Outside run</span>
                        <span>—</span>
                      </>
                    ) : (
                      <>
                        <button
                          className="link"
                          aria-label={"Inspect observation at " + clock(i + k)}
                          onClick={() => seek(i + k)}
                        >
                          {observed.toFixed(2)} ms
                        </button>
                        <code>{Math.abs(f - observed).toFixed(2)} ms</code>
                      </>
                    )}
                  </div>
                );
              })}
              <p>
                ¹ Absolute forecast error. Select an observation to move the
                replay there.
              </p>
              <h3>Recorded risk signals</h3>
              {Object.entries(frame.risk).map(([key, v]) => (
                <div className="item" key={key}>
                  <strong>{label(key)}</strong>
                  <span className="tag">{label(v.state)}</span>
                  <p>
                    {v.score == null
                      ? "No numeric score in this state."
                      : "Score " +
                        v.score.toFixed(3) +
                        " · threshold " +
                        v.threshold}
                  </p>
                </div>
              ))}
            </>
          )}
        </section>
        <section className="panel">
          <h2>Anomaly detector</h2>
          <p>
            {label(models.detector.algorithm)} · {models.detector.version}
          </p>
          <dl>
            <dt>Current sample</dt>
            <dd>{frame.score.toFixed(4)}</dd>
            <dt>Threshold</dt>
            <dd>{frame.threshold.toFixed(4)}</dd>
            <dt>Severity</dt>
            <dd>{label(frame.severity)}</dd>
          </dl>
          <h3>Frozen simulator test</h3>
          <dl>
            <dt>F1</dt>
            <dd>{pct(detector.test_f1)}</dd>
            <dt>Recall</dt>
            <dd>{pct(detector.test_recall)}</dd>
            <dt>False positives</dt>
            <dd>{(100 * detector.test_fpr).toFixed(2)}%</dd>
          </dl>
        </section>
      </div>
      <section className="panel">
        <header>
          <h2>Prediction model comparison</h2>
          <span className="tag">Frozen simulator test</span>
        </header>
        <p>
          {models.limitations} Neither release warned ahead of any of the{" "}
          {models.outlook[0]!.degradation.leads["0"]} sudden latency onsets.
          These metrics do not measure production performance.
        </p>
        <div className="pair">
          {models.outlook.map((r) => (
            <div key={r.version} className="inset">
              <header>
                <strong>{r.version}</strong>
                <span className="tag">{label(r.status)}</span>
              </header>
              <div className="comparison label">
                <span>Target</span>
                <span>Precision</span>
                <span>Recall</span>
                <span>F1</span>
              </div>
              {(["pressure", "degradation"] as const).map((k) => (
                <div className="comparison" key={k}>
                  <span>{label(k)}</span>
                  <code>{pct(r[k].precision)}</code>
                  <code>{pct(r[k].recall)}</code>
                  <code>{pct(r[k].f1)}</code>
                </div>
              ))}
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
export function Recovery({ run, i, seek }: Position) {
  const a = run.action;
  return (
    <div className="split">
      <div className="stack">
        <section className="panel">
          <header>
            <h2>Recorded simulator recovery</h2>
            <span className="tag good">
              <CheckCircle2 size={15} />
              {label(a.outcome)} at {clock(run.verification.at(-1)!)}
            </span>
          </header>
          <p>
            {a.hypothesis} · {run.service}. {a.effect}
          </p>
          <div className="comparison label">
            <span>Interval</span>
            <span>Latency</span>
            <span>Score</span>
            <span>Degraded</span>
          </div>
          {[run.review, ...run.verification, run.samples.length - 1].map(
            (n, j) => {
              const s = run.samples[n]!;
              return (
                <button
                  key={n}
                  className="comparison"
                  aria-pressed={i === n}
                  onClick={() => seek(n)}
                >
                  <span>
                    <time>{clock(n)}</time>
                    <small>
                      {j === 0 ? "Before" : j === 4 ? "Final" : "Check " + j}
                    </small>
                  </span>
                  <code>{s.latency.toFixed(2)} ms</code>
                  <code>{s.score.toFixed(3)}</code>
                  <code>
                    {s.trace.filter(bad).length} / {s.trace.length}
                  </code>
                </button>
              );
            },
          )}
          <p>{a.verification}</p>
        </section>
        <section className="panel">
          <h2>Review and execution receipt</h2>
          <p>
            <strong>{a.reviewer}</strong> · A scripted test operator used the
            application’s approval and release endpoints. These actions are
            historical. No human approved this fixture.
          </p>
          <div className="inset">
            <code>{a.action}</code> · {a.policy}
            <p>
              Recorded effect duration {a.duration.toFixed(2)} ms. Verification
              required later observations.
            </p>
          </div>
          {a.history.map((state) => (
            <div key={state.revision} className="item">
              <strong>{label(state.state)}</strong>
              <code>r{state.revision}</code>
              {state.state === "approved" && (
                <p>{a.reviewer} approved the bound proposal.</p>
              )}
              {state.state === "executing" && (
                <p>Separate release by the {a.reviewer.toLowerCase()}.</p>
              )}
            </div>
          ))}
          <h3>Proposal digest · SHA-256</h3>
          <code>{a.digest}</code>
        </section>
      </div>
      <div className="stack">
        <section className="panel">
          <h2>Incident lifecycle</h2>
          <p>
            All recorded transitions. The highlight follows the selected
            interval.
          </p>
          {run.transitions.map((t, j) => (
            <button
              className="transition"
              key={t.revision}
              aria-pressed={
                i >= t.step && i < (run.transitions[j + 1]?.step ?? Infinity)
              }
              onClick={() => seek(t.step)}
            >
              <time>{clock(t.step)}</time>
              <span>{label(t.state)}</span>
              <code>r{t.revision}</code>
            </button>
          ))}
        </section>
        <section className="panel">
          <h2>Policy limits</h2>
          <h3>Risk</h3>
          <p>{a.risk}</p>
          <h3>Uncertainty</h3>
          <p>{a.uncertainty}</p>
          <h3>Rollback</h3>
          <p>{a.rollback}</p>
        </section>
      </div>
    </div>
  );
}
export function Evidence({ run }: { run: Scenario }) {
  return (
    <div className="pair">
      <section className="panel">
        <header>
          <h2>Recording provenance</h2>
          <FileCheck2 size={19} />
        </header>
        <p>
          Captured with the SentinelAI commerce simulator in an isolated
          database. The scripted synthetic reviewer followed the approval
          workflow. Times are relative to the first observation.
        </p>
        <dl>
          <dt>Schema</dt>
          <dd>{run.schema}</dd>
          <dt>Recording date · UTC</dt>
          <dd>{run.date}</dd>
          <dt>Seed / traffic</dt>
          <dd>
            {run.seed} / {run.pattern}
          </dd>
          <dt>Source events</dt>
          <dd>{run.eventCount}</dd>
          <dt>Observations</dt>
          <dd>
            {run.samples.length} × {run.cadence} s
          </dd>
          <dt>Investigation</dt>
          <dd>{run.report.mode}</dd>
          <dt>Cited claims</dt>
          <dd>{run.report.claims.length}</dd>
        </dl>
        <p>
          The export retains selected measurements, linked logs, citation fields
          and approval states. Raw identifiers are omitted. Model results are
          frozen. Playback runs entirely in the browser.
        </p>
        <a href="./notices.txt">Third-party notices</a>
      </section>
      <section className="panel">
        <h2>Integrity · SHA-256</h2>
        <p>
          The build verifies the sanitized recording and model summary against a
          reviewed manifest. Model hashes identify the local serving artifacts.
        </p>
        {[
          [label(run.key), manifest.files[run.key].sha256],
          ["Model summary", manifest.files.models.sha256],
          ["Frozen evaluation", models.ledgerHash],
          [models.detector.version, models.detector.evaluation.sha256],
          ...models.outlook.map((r) => [r.version, r.sha256]),
        ].map(([name, hash]) => (
          <div key={name} className="digest">
            <strong>{name}</strong>
            <code>{hash}</code>
          </div>
        ))}
      </section>
    </div>
  );
}
