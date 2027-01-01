# Commerce prediction contract

The sole input boundary is a newly accepted native commerce batch. The existing simulator calls the detector, then [prediction capture](../../backend/app/prediction/online.py), inside the advance transaction. Incident promotion independently consumes the existing detector path. GET requests never generate a prediction. Application imports, user reports, feedback and generated text have no route to fitting or inference.

## Dataset and clocks

[The generator](../../backend/training/predictive_data.py) fixes 80 independent seeds and 48 intervals per run. A fresh UTC start every 360 seconds leaves 125 seconds between the final observation and the next run. This exceeds the lookback plus horizon. There are 48 training, 16 validation and 16 test runs in strict chronological order. Each block of 16 covers the fifteen native fault types once and one no-injection case. Fault onset is drawn from steps 10–37, duration from 3–9 steps. Steady, burst and diurnal profiles rotate. Native fault signatures are untouched. Reusing the same generator and profiles limits external validity.

Each partition emits canonical JSON lines keyed by run, service and observation time. The [manifest](../ml/evidence/outlook/manifest.json) records generation parameters and partition SHA-256 values. The generator rejects repeated seeds and groups, mixed partitions, time overlap and incomplete batches. Native event models check units and numeric bounds. The projection rejects duplicate measurements, inconsistent batch scope, nonfinite or negative values, invalid counts, impossible percentages and errors exceeding requests. Missing required values or gaps prevent scoring until six consecutive observations return. Database pool use is required only for the database.

The final two timestamps of each run have no complete evaluation horizon. The first five have incomplete history. The remaining 41 origins per service give 21,648 training, 7,216 validation and 7,216 test examples. The database contributes 656 test origins for pool utilization. At inference the latest window can be scored immediately. Realized loss waits for both future intervals.

## Inputs and labels

The [shared projection](../../backend/app/prediction/core.py) accepts only the ordered metric values. For each metric it emits current value, lags of 5, 20 and 25 seconds, six-point mean, population standard deviation and change from the previous sample divided by five seconds. The first and last samples span 25 seconds. Each sample summarizes a five-second interval.

| Signal | Measurement | Output unit |
|---|---|---|
| Mean latency | latency_mean | ms |
| Error rate | 100 × error_count / request_count | % |
| Request rate | request_count / 5 | req/s |
| CPU and memory | cpu_utilization and memory_utilization | % |
| Database pool | pool_utilization | % |

The 43rd input marks pool availability. Non-database windows carry seven zero placeholders for the absent pool block. Missing database values cannot use that encoding. The trained classifiers receive no IDs, timestamps, run position, simulated health, logs, scenario, origin, schedule, future observations, incident state or operator decisions. The per-service comparator uses the service key to retrieve a training frequency. The training service key also partitions drift references. Scenario categories appear only in the generator and offline evaluation breakdown.

For each target independently, exclude origins already meeting the condition. Label a healthy origin positive when either of the following two five-second observations reaches the target. A positive lead is five or ten simulated seconds to the first crossing. Affected services can remain eligible for the separate traffic target. The application displays an existing crossing as **Already observed**. Time before a detected incident is never counted as pre-onset lead unless the measurement itself is still below threshold.

## Persistence and API

[Migration 0008](../../backend/migrations/versions/0008_predictions.py) adds prediction_points keyed by workspace, run, service and time, and model_decisions keyed by workspace and revision. Run deletion cascades to observations. Runs have up to 121 points per service, eleven services and the existing seven-day retention limit. The batch index reads at most 55 previous points. The registry has up to 256 decisions per workspace and cascades with that workspace. PostgreSQL enables RLS on both tables. Native serving uses SQLite.

All [routes](../../backend/app/api/v1/prediction.py) are relative to `/api/v1/workspaces/{wid}`. Session verification, scope, role, body admission, a 120-request per-peer minute limit shared with account operations, two concurrent analysis slots, a two-second SQL deadline and sanitized request IDs apply. The client aborts obsolete requests and uses the existing ten-second network deadline.

| Operation | Inputs and result | Authority |
|---|---|---|
| GET /predictions | run_id and service_id, optional exclusive before in UTC seconds. Up to 24 newest matching points, next_before, active version, receipt age, status and latest drift window. | Members and isolated guest |
| POST /predictions/feedback | run_id, service_id, opening at and verdict useful or false_alarm. One review per warning opening. | Owner, administrator or engineer |
| GET /models | Optional exclusive before revision. Pinned metadata, calibration and errors, workspace states and up to 12 decisions in descending order. | Members and isolated guest |
| POST /models | Strict revision, version and action validate, promote or rollback. Returns updated registry. | Owner only |

An expired identity receives 401, a forbidden action 403, an inaccessible workspace, run or warning 404, a repeated feedback or invalid transition 409, a stale revision 412 and invalid input 422. The client can refresh after a conflict or retry after a transient failure. Each decision carries an ID used as the authorized security receipt target. Feedback audit targets the scoped run.

## Warning behavior

A fresh sample above the selected threshold opens an advisory. Further qualifying points up to 15 simulated seconds after the last qualifying point share that opening. The next current estimate can return to normal or show an observed crossing immediately. A new opening requires more than 15 seconds of quiet. Review the opening and subsequent timestamps in **Early warnings**. Missing history, failed verification, paused or stopped traffic, a release change awaiting new data or a receipt older than 30 wall-clock seconds suppress live presentation. Receipt age uses server time. Forecast timestamps, cooldown and lead use simulation time. A stopped run keeps historical measurements.

## Live updates

Monitoring and all four Predictions views share one visible-tab operator timer. A normal tick is scheduled after 5.5 seconds. Panel changes keep the timer. Hidden tabs skip ticks and generate no catch-up data. Viewers read the latest catalog every six seconds and never advance traffic. The server checks membership, run identity, optimistic version, cadence and storage on each write. Only the accepted transaction records telemetry, detection and prediction points. A model selection or confirmation dialog is independent of point invalidation.

After an accepted version change, refresh the selected service's points. A 15-second read also checks for stale or unavailable data. Receipt age starts with the server estimate and advances locally each second. The current view treats an interrupted update, a mismatched latest timestamp, paused or stopped traffic, an unavailable release or a receipt over 30 seconds old as historical. The history cursor affects the point list only. Drift uses the newest 60 intervals of the selected run and filters by active version.

After an ambiguous tick, read the current catalog before a new versioned tick. A transient catalog read gets one retry after two seconds. A network failure or HTTP 408, 412, 500, 502, 503 or 504 on a tick allows at most two further automatic ticks after successful reconciliation, spaced by 5.5 and 11 seconds. A failed reconciliation, exhausted retries, quota or access denial stops automatic writes. Manual commands are never automatically repeated by this scheduler. A refresh rechecks the saved state. See [capacity and recovery](telemetry.md#simulator-capacity) and [browser regression](../../frontend/tests/browser/progression.spec.ts).
