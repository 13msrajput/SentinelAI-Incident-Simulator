import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { account } from "../../services/identity";
import {
  metrics,
  pct,
  title,
  type Ledger,
  type Registry,
  type Release,
} from "./data";

export function Models({
  data,
  base,
  changePage,
}: {
  data: Registry;
  base: string;
  changePage: (n: number) => void;
}) {
  const cache = useQueryClient();
  const [action, setAction] = useState<{
    action: string;
    version: string;
    revision: number;
  } | null>(null);
  const mutation = useMutation({
    networkMode: "always",
    mutationFn: () => account<Registry>(base + "/models", "POST", action),
    onSuccess: () => {
      setAction(null);
      changePage(257);
      void cache.invalidateQueries({
        queryKey: [base.split("/")[2], "commerce", "outlook"],
      });
    },
  });
  const ledger = data.ledger;
  if (!ledger)
    return (
      <p role="alert">
        Verified registry unavailable. Refresh after restoring the pinned
        release.
      </p>
    );
  function button(r: Release) {
    if (!data.can_manage || !r.verified || r.status === "active") return null;
    const op =
      r.status === "candidate"
        ? "validate"
        : r.version === "outlook-1"
          ? "rollback"
          : "promote";
    return (
      <button
        disabled={!!action || data.revision >= 256}
        onClick={() => {
          mutation.reset();
          setAction({
            action: op,
            version: r.version,
            revision: data.revision,
          });
        }}
      >
        {
          { validate: "Validate", promote: "Promote", rollback: "Roll back" }[
            op
          ]
        }{" "}
        {r.version}
      </button>
    );
  }
  const last = data.history.at(-1);
  return (
    <section className="panel">
      <header className="panel-title">
        <h2>Model registry</h2>
        <span>{data.can_manage ? "Workspace owner" : "Read only"}</span>
      </header>
      <div className="outlook-body">
        <p>
          {ledger.name} · {ledger.schema_id} · {ledger.horizon} s horizon
        </p>
        <p>
          Trained {ledger.trained.slice(0, 19).replace("T", " ")} UTC on{" "}
          {ledger.dataset}.
        </p>
        <p>
          {ledger.limitations} Both releases use the same estimators. The second
          restricts pressure warnings to high scores.
        </p>
        <div
          className="outlook-scroll"
          tabIndex={0}
          role="region"
          aria-label="Approved releases"
        >
          <table>
            <thead>
              <tr>
                <th>Version</th>
                <th>Status</th>
                <th>Integrity</th>
                <th>Pressure threshold</th>
                <th>Bytes</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {ledger.releases.map((r) => (
                <tr key={r.version}>
                  <th>{r.version}</th>
                  <td>{r.status}</td>
                  <td>{r.verified ? "Verified" : "Unavailable"}</td>
                  <td>{pct(r.risks.pressure.threshold)}</td>
                  <td>{r.bytes.toLocaleString()}</td>
                  <td>{button(r) ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {action && (
          <div className="outlook-confirm">
            <p>
              {action.action === "validate"
                ? "Verify compatibility before promotion."
                : "This changes future predictions in this workspace. Prior records keep their original version."}
            </p>
            <button
              className="action"
              disabled={mutation.isPending || action.revision !== data.revision}
              onClick={() => mutation.mutate()}
            >
              Confirm {action.action}
            </button>{" "}
            <button
              disabled={mutation.isPending}
              onClick={() => {
                mutation.reset();
                setAction(null);
              }}
            >
              Cancel
            </button>
          </div>
        )}
        {mutation.isError && (
          <p role="alert">
            Model change rejected. Cancel, refresh and verify the release and
            your role.
          </p>
        )}
        {mutation.isSuccess && (
          <p role="status">
            Decision recorded. Active release · {mutation.data.active}
          </p>
        )}
        <details>
          <summary>Checksums and training parameters</summary>
          <p>Dataset SHA-256 · {ledger.dataset_sha256}</p>
          {ledger.releases.map((r) => (
            <p key={r.version}>
              {r.version} SHA-256 · {r.sha256}
            </p>
          ))}
          {Object.entries(ledger.config).map(([k, v]) => (
            <p key={k}>
              {k} · {JSON.stringify(v)}
            </p>
          ))}
        </details>
        <h3>Lifecycle history</h3>
        {data.history.length === 0 ? (
          <p>
            This workspace uses the default release. No lifecycle decisions yet.
          </p>
        ) : (
          <ol>
            {data.history.map((e) => (
              <li key={e.id}>
                {new Date(e.created * 1000)
                  .toISOString()
                  .slice(0, 19)
                  .replace("T", " ")}{" "}
                UTC · {e.action} {e.version} · revision {e.revision}
              </li>
            ))}
          </ol>
        )}
        <div>
          {last && last.revision > 1 && (
            <button onClick={() => changePage(last.revision)}>
              Older decisions
            </button>
          )}
          {data.history[0] && data.history[0].revision < data.revision && (
            <button onClick={() => changePage(257)}>Newest decisions</button>
          )}
        </div>
      </div>
    </section>
  );
}

export function Performance({
  ledger,
  active,
}: {
  ledger: Ledger;
  active: string;
}) {
  const [version, setVersion] = useState(active);
  const [metric, setMetric] = useState(2);
  const selected = ledger.releases.find((r) => r.version === version)!;
  const [key, label, unit] = metrics[metric] ?? metrics[2];
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>Model performance</h2>
        <label>
          Release
          <select value={version} onChange={(e) => setVersion(e.target.value)}>
            {ledger.releases.map((r) => (
              <option key={r.version}>{r.version}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="outlook-body">
        <p>
          Held-out simulator runs · {ledger.dataset} · 10 s onset horizon.{" "}
          {ledger.limitations}
        </p>
        {Object.entries(selected.risks).map(([target, r]) => (
          <div key={target} className="outlook-results">
            <h3>
              {title(target)} · {r.algorithm}
            </h3>
            <p>
              {r.leads["10"] ?? 0} early by 10 s · {r.leads["5"] ?? 0} early by
              5 s · {r.leads["0"] ?? 0} missed ·{" "}
              {r.false_alerts_per_service_hour.toFixed(2)} false openings per
              service-hour
            </p>
            <div
              className="outlook-scroll"
              tabIndex={0}
              role="region"
              aria-label={title(target) + " model comparison"}
            >
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Precision</th>
                    <th>Recall</th>
                    <th>F1</th>
                    <th>AP</th>
                    <th>ROC AUC</th>
                    <th>FPR</th>
                    <th>Brier</th>
                    <th>ECE</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.values(ledger.comparison[target] ?? {}).map(
                    (base) => {
                      const s = base.algorithm === r.algorithm ? r : base;
                      return (
                        <tr key={s.algorithm}>
                          <th>
                            {s.algorithm}
                            {s === r ? " · selected" : ""}
                          </th>
                          <td>
                            {s.matrix[0][1] + s.matrix[1][1]
                              ? pct(s.precision)
                              : "—"}
                          </td>
                          <td>{pct(s.recall)}</td>
                          <td>{s.f1.toFixed(3)}</td>
                          <td>{s.average_precision.toFixed(3)}</td>
                          <td>{s.roc_auc.toFixed(3)}</td>
                          <td>{pct(s.fpr)}</td>
                          <td>{s.brier.toFixed(4)}</td>
                          <td>{s.ece.toFixed(4)}</td>
                        </tr>
                      );
                    },
                  )}
                </tbody>
              </table>
            </div>
            <details>
              <summary>Confusion matrix and calibration</summary>
              <p>
                True negatives {r.matrix[0][0]} · False positives{" "}
                {r.matrix[0][1]} · False negatives {r.matrix[1][0]} · True
                positives {r.matrix[1][1]}
              </p>
              <div
                className="outlook-scroll"
                role="region"
                tabIndex={0}
                aria-label="Calibration by score band"
              >
                <table>
                  <thead>
                    <tr>
                      <th>Score band</th>
                      <th>Samples</th>
                      <th>Mean score</th>
                      <th>Observed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.bins.map((b) => (
                      <tr key={b.bin}>
                        <td>
                          {b.bin * 10}–{b.bin * 10 + 10}%
                        </td>
                        <td>{b.n}</td>
                        <td>{pct(b.predicted)}</td>
                        <td>{pct(b.observed)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
        ))}
        <small>
          AP is step-weighted area under the precision–recall curve. ECE uses
          ten score bins. A dash indicates no predicted positives.
        </small>
        <div className="outlook-line">
          <h3>Forecast errors · {unit}</h3>
          <label>
            Forecast metric
            <select value={metric} onChange={(e) => setMetric(+e.target.value)}>
              {metrics.map(([id, text], i) => (
                <option value={i} key={id}>
                  {text}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div
          className="outlook-scroll"
          tabIndex={0}
          role="region"
          aria-label={label + " errors"}
        >
          <table>
            <thead>
              <tr>
                <th>Horizon</th>
                <th>Method</th>
                <th>MAE</th>
                <th>RMSE</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(ledger.forecasts).flatMap(([h, table]) =>
                Object.entries(table[key] ?? {}).map(([method, e]) => (
                  <tr key={h + method}>
                    <td>+{h} s</td>
                    <td>
                      {method}
                      {ledger.methods[h]?.[key] === method ? " · selected" : ""}
                    </td>
                    <td>{e.mae.toFixed(3)}</td>
                    <td>{e.rmse.toFixed(3)}</td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
