# Incident management contract

An anomaly is one scored service interval. A correlated group relates admitted abnormal intervals through dependency and trace evidence. An incident gives an operator responsibility for tracking a problem to a decision. In the native API, a successful simulator advance processes its resulting observations and promotes each ranked or uncertain correlated group. An insufficient group stays visible in the investigation view. Normal traffic can produce no groups. Private application incidents can also be opened manually for a registered service.

## Identity, evidence and recurrence

The automatic source key combines the commerce run UUID and the earliest evidence UUID from the correlated group, within the workspace and environment. The server rebuilds the full bounded run window (15 minutes covers all 121 ticks) independently of browser filters. Reprocessing an existing key leaves creation history intact. Newly implicated services and verified recovery produce additional events. Separate groups keep separate incident IDs. A subsequent episode with the same leading candidate in the same run can reference the prior recovered episode. That reference expresses a possible relationship. A manual request key deduplicates retries, including after a later edit. Reusing the key with different creation fields returns 409.

Creation uses only accepted operational observations and graph rankings. Simulator scenarios, control states, labels and origins stay outside promotion and confirmation. The system preserves the initial severity at creation. At least three implicated services and a leading interval error fraction of at least 10% give critical severity. An error span or local saturation gives high severity. Other supported groups receive medium. An operator may choose any of low, medium, high or critical with a reason. Severity sorting supplies queue triage. There is no independent priority measurement.

Each captured snapshot records event-time bounds, latest health receipt, run through its incident, capture time through its event, feature schema, observed prediction release, correlation/ranking version and digest of the directed edge set. Candidate exemplars preserve detector score and threshold, latency, errors, saturation, supporting metric/log/trace/span references, missing signals and competing dependencies. The leading candidate’s caller paths describe potential impact. Per-service health describes observed conditions. Healthy recovery samples carry their source IDs and both clocks. Snapshot revision identifies the evidence used for an assessment. Accept, reject, alternative and unknown assessments are append-only. The current assessment is the latest operator entry. Its reason and author are inspectable alongside the original ranking.

A snapshot describes the evidence read in that transaction. The latest health receipt is a partial watermark. The system has no global ingestion watermark or complete replica of past telemetry. Later arrivals, source expiration and new ranking code can change a reconstructed group. Stored snapshots retain their original contents. A fresh capture can explicitly record missing evidence. If the entire run has expired, live reconstruction is unavailable. Raw links depend on seven-day source retention. Incident summaries expire 90 days after creation. Guest expiry cuts access at 30 minutes and workspace removal cascades to both incident tables. The cleanup sweep removes up to 32 expired incidents at a time.

## Lifecycle and operator authority

Every transition requires a current eligible role, expected revision and a reason. Wall-clock UTC seconds record creation, acknowledgement, resolution, closure and the audit receipt. Detection, grouped observations and recovery have their own observation clock. Revision establishes total order when several decisions occur within one second.

| From | To | Additional precondition or effect |
|---|---|---|
| Detected | Acknowledged | Record acknowledgement |
| Acknowledged | Investigating | Begin investigation |
| Investigating | Mitigating | Record the response decision |
| Mitigating | Investigating | Record renewed investigation |
| Investigating or mitigating | Resolved | Capture fresh verified recovery, or reference a verified manual response for a manually opened incident |
| Resolved | Investigating | Reopen, clear the current resolution timestamp and preserve the earlier resolution event |
| Resolved | Closed | Record closure |
| Closed | — | Review revisions and follow-up work remain available |

For automatic incidents, resolution recomputes evidence in the write transaction. Require correlated group recovery and two consecutive complete scored ticks five simulated seconds apart after the last group hit. Every implicated service must have a healthy observation and be free of scored anomalies at both ticks. The most recent complete tick must cover the latest interval, and healthy samples must be received within 30 wall-clock seconds. Stop, pause, empty intervals and elapsed time provide no positive measurements. Recovery emits an event. The operator still decides when to resolve. For manual incidents, the latest response after reopening must explicitly record operator verification and its description. The report identifies this human attestation.

Owners, administrators and engineers may create, assign, classify, capture, assess, transition, review, track follow-ups and export. Viewers may read the queue, detail, timeline, context and analytics. Demo sessions exercise the write workflow in their own commerce environment. For a private assignee, verify active non-viewer membership at assignment time. Demoting or removing an incident's assignee releases the assignment and records the change. Ownership grants no permissions. A follow-up records its responsible member at creation. Historical authorship and follow-up attribution survive subsequent membership changes.

Notes, response records, assessments, reviews and action completions append immutable entries. Draft and final reviews can receive a new revision. A follow-up has an originating revision and may be completed once. The actor, recorded time and completion reason are retained. Manual responses label a proposal, an operator-reported action or operator verification. Text is inert. Notes and reviews render as text through React. The API rejects common credential patterns, email addresses and recognized private paths. Free text can still contain sensitive material outside these patterns.

### Delayed decisions and the two clocks

Monitoring advances a running simulator every 5.5 seconds while the tab is visible to an operator. The server enforces five seconds between ordinary ticks. Navigating to incident detail, topology or traces ends that loop. A run can still say running while its last displayed service states age. Reconstruction ends at the newest retained event of the original run. A later log can alter that window or provide corroboration, but it supplies no health receipt.

Choosing Resolved requests a scoped check. The check reads the original run, recomputes the evidence and returns the revision, verdict and times. Only a manual incident uses the most recent verified response since reopening. A successful simulated check expires at the earliest required receipt plus 30 seconds. The countdown uses the server's check time and elapsed browser time. A missing or incomplete pair, anomalous measurement or stale receipt prevents verification. A stopped or paused run adds no samples. A previously observed pair can qualify only while still valid.

**Collect fresh observations** explicitly requests up to two normal version-checked simulator ticks, 5.5 seconds apart, on the incident's running source. The operator can draft the resolution first. The timer is confined to the visible resolution form. A revision change requires review. The operation can append a recovery event through ordinary promotion. It never submits the lifecycle decision. Check again only reads. Capture current evidence stores a point-in-time assessment, including a possible stale verdict. Resolution independently checks again within the write transaction and appends its own snapshot. No earlier snapshot or prior recovery event can authorize a later resolution.

## Persistence, limits and wire operations

Migration `0006_incidents` adds an indexed current projection and an ordered journal. Composite keys scope every event to its parent workspace, environment and incident. A security receipt stores action, target, request ID, actor and time. The incident event holds the domain facts and reason. The two records and projection commit in the existing authorization transaction. SQLite takes an immediate write lock. Updates compare the current revision in SQL. A stale client gets 412, an illegal transition gets 409, an inaccessible resource gets 404 and a disallowed role gets 403. Database lock or deadline failure is retryable as 503. The browser refreshes after a conflict. Database administrator access remains outside append-only API guarantees.

Begin with `/api/v1/workspaces/{wid}/environments/{env}/incidents`. All operations reauthorize membership. The environment is either `commerce` or `application`.

| Verb and suffix | Request or result |
|---|---|
| GET collection | Search title/reference, exact service, status, severity or assignee. UTC creation bounds are inclusive since and exclusive until. Sort newest, oldest or by severity. Each page has up to 20 items and a next offset. Concurrent inserts may shift offsets. |
| POST collection | Request key UUID, title, description, severity and service. The server sets identity, state and timestamps. |
| GET /analytics | Environment totals, active and reopened counts, severity distribution, acknowledgement and resolution durations. |
| GET /{id} | Current projection, permitted transitions, latest stored snapshot, latest assessment, latest postmortem and pending actions. |
| GET /{id}/resolution | Operator-only check for a structurally eligible state. Returns revision, checked_at, state, valid_until, latest_receipt, run_state and run_version. No incident write. |
| POST /{id}/commands | Integer revision plus a strictly validated, discriminated change. Kinds are transition, assignment, severity, tags, note, response, snapshot, assessment, postmortem, follow_up and completed. Duplicate stale commands cannot add a second event. |
| GET /{id}/timeline | Ascending revision, actor, wall-clock time, request ID and facts. Use after and next_after for stable keyset paging. |
| GET /{id}/context | Typed incident detail and the latest eight operator notes, responses or resolutions. All text remains untrusted input for future consumers. |
| GET /{id}/report | Bounded JSON attachment in revision order from stored facts, with report-local member aliases. Export adds an audit receipt. JSON is the only incident export format. |

The native envelope limits ordinary request bodies to 4 KiB. Incident title, reason, tag count, workspace inventory, operator revisions and explicit snapshots are bounded at 120 characters, 512 characters, eight, 512, 128 and twelve respectively. Capture, detail and analytics use the shared two analysis slots and two-second SQL deadline. The operational tick uses the existing simulation admission limits and bounded graph reconstruction. Saturated storage can reject new creations with 429. The incident tables enable default-deny PostgreSQL RLS. Serving and contention measurements apply to SQLite.

## Response analytics

The cohort contains authorized incidents in the selected environment created in the last 90 days. Each incident counts once. Active excludes resolved and closed. Reopened counts distinct incidents with a reopen event. MTTA uses first acknowledgement minus creation. MTTR uses current resolution minus creation, including elapsed time before reopening. A reopened, unresolved incident leaves the resolution denominator until resolved again. Missing and reversed timestamps are excluded. Mean and median carry the contributing count. An empty sample yields null, shown as a dash. An observed same-second response can legitimately measure zero. Operator-wall-clock time and virtual event time are never subtracted. The offline scenario evaluation measures simulated delay against known injected onset. Production MTTD, customer impact and financial impact are unavailable.

To reconcile the display, select the same authorized cohort in a read-only transaction. Order journal entries by incident and revision. Compare the first acknowledgement and latest applicable resolution against creation using the recorded wall-clock seconds. Match the event-derived durations to the projection before aggregating. A historical recovery observation, snapshot or postmortem does not move either timestamp. Review needs no new command, simulation tick or export. [Incident tests](../../backend/tests/test_incidents.py)
