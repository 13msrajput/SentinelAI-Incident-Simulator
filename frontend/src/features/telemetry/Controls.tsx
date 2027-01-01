import { useState } from "react";
import { label, type Catalog } from "./data";
export function Controls({
  catalog,
  busy,
  execute,
}: {
  catalog: Catalog;
  busy: boolean;
  execute: (action: string, options?: Record<string, unknown>) => void;
}) {
  const [scenario, setScenario] = useState("database_pool_exhaustion");
  const [seed, setSeed] = useState("42"),
    [pattern, setPattern] = useState("steady");
  const room = catalog.capacity;
  const noTick = !!room && room.remaining < room.tick;
  const noStart = !!room && room.remaining < room.start;
  const run = catalog.run,
    active = run && run.state !== "stopped";
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>Simulator control</h2>
        <strong className="count">
          {active && noTick ? "Capacity reached" : (run?.state ?? "idle")}
        </strong>
      </div>
      <fieldset className="sim-controls" disabled={busy}>
        {!active ? (
          <>
            <label>
              Random seed
              <input
                type="number"
                min="0"
                max="2147483647"
                required
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
              />
            </label>
            <label>
              Traffic profile
              <select
                value={pattern}
                onChange={(e) => setPattern(e.target.value)}
              >
                {["steady", "burst", "diurnal"].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <button
              className="action"
              disabled={
                noStart ||
                !seed ||
                !Number.isInteger(+seed) ||
                +seed < 0 ||
                +seed > 2147483647
              }
              onClick={() => execute("start", { seed: +seed, pattern })}
            >
              Start traffic
            </button>
          </>
        ) : (
          <>
            <p>
              Seed {run.seed} · {run.pattern} traffic · Step {run.step}
            </p>
            <label>
              Fault scenario
              <select
                value={scenario}
                onChange={(e) => setScenario(e.target.value)}
              >
                {catalog.scenarios.map((s) => (
                  <option key={s} value={s}>
                    {label(s)}
                  </option>
                ))}
              </select>
            </label>
            {run.fault ? (
              <div className="fault-info">
                <strong>{label(run.fault.scenario)}</strong>
                <p>
                  {run.fault.origin} · {run.fault.symptom}
                </p>
                <p>
                  Steps {run.fault.start_step}–
                  {run.fault.start_step + run.fault.duration - 1}. Affected
                  services include {run.fault.affected.join(", ")}.
                </p>
                <button
                  disabled={noTick || run.state === "paused"}
                  onClick={() => execute("restore")}
                >
                  Restore traffic
                </button>
              </div>
            ) : (
              <button
                className="action"
                disabled={noTick || run.state === "paused"}
                onClick={() => execute("fault", { scenario })}
              >
                Activate fault
              </button>
            )}
            <div className="sim-actions">
              <button
                disabled={noTick && run.state === "paused"}
                onClick={() =>
                  execute(run.state === "running" ? "pause" : "resume")
                }
              >
                {run.state === "running" ? "Pause" : "Resume"}
              </button>
              <button onClick={() => execute("stop")}>Stop</button>
              <button disabled={noStart} onClick={() => execute("reset")}>
                Reset run
              </button>
            </div>
          </>
        )}
      </fieldset>
    </section>
  );
}
