# Native detection contract

An accepted commerce simulator advance persists its telemetry observations, one prediction per service and any grouped alert in a single workspace-authorized transaction. Late private imports remain application observations outside the trained population. A single batch has at most 100 events, eleven service points and twelve historical intervals per service. The API has one worker, the native writer transaction serializes advances, and optimistic command versions and scoped unique keys prevent duplicate observations. Failed telemetry admission also rolls back detection. Run state and evaluator labels are unavailable to the prediction function.

Revision `0004_detection` adds `detection_points` and `detection_groups`. Each point references its workspace-owned source telemetry event and run. Group membership uses a scoped composite foreign key. A unique stream/time index supports service history, and a group index supports summaries. Deleting an expired observation removes its point. Run/guest expiry cascades to both new tables. Group counts are bounded by accepted simulation intervals, existing retained-run caps and retention. Existing telemetry observations are preserved without retroactive scoring. Migration downgrade drops detector evidence. Rehearse on a disposable copy. Restore a verified backup before any rollback affecting private data.

All operations use the prefix `/api/v1/workspaces/{wid}/detection`. Membership and demo scope are rechecked for each call. The inherited limits on bodies, query length, peer admission and database access apply. Lists and details expose sanitized numeric evidence.

| Operation | Contract |
|---|---|
| GET /model | Availability, model version, feature schema, selected algorithm and threshold, dataset, held-out evaluation and up to 64 workspace-owned run references for the history selector. A missing or invalid pin/artifact reports unavailable. |
| GET /timeline | Required run_id and service_id, minutes 1–1440, optional exclusive UTC-second before cursor. Up to 60 service points newest first, next_before and up to 20 recent run-wide alert summaries including affected services, count, recovery and feedback. Window follows the selected run clock. |
| GET /observations/{event_id} | Workspace-owned point, simulation occurrence time and wall-clock inference timestamp, severity, score, threshold, version, observed signals, unit and expected range. Missing and unavailable results have null scores. |
| POST /runs/{rid}/groups/{opened}/feedback | Private editors can set useful or false_alarm on a retained group. The audit entry and update commit together. Guests and viewers have read-only detection access. |

Source IDs and times join approved telemetry and evidence. The native run has a single commerce environment. The service timeline key includes workspace, run, service, time window and pagination. Model and evidence requests use the existing abortable session client. Detection provides a symptom group for later incident workflows. Hosted serving and PostgreSQL tenant policies remain release work.
