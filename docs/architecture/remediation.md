# Simulator remediation contract

The [incident review](../../frontend/src/features/remediation/Review.tsx) asks what changed, whether policy permits a response and whether the measurements improved. It uses [scoped routes](../../backend/app/api/v1/remediation.py), [evidence rules](../../backend/app/remediation/evidence.py), [policy](../../backend/app/remediation/policy.py) and a [durable journal](../../backend/app/remediation/store.py). The native profile runs on one CPU worker, with no generation or external administration in this path.

## Action catalog

`commerce.restore` is the only action. Its parameter schema has **no user-supplied simulator fields**. The server constructs a strict `Command(action="restore", version=proposal.run_version)` for the incident's original commerce run. The decision identifies a single disturbance through its target, step, run ID and version. Risk is moderate because a successful restore ends the current experiment early. It resumes the existing seeded profile, including any burst or diurnal pattern. Restoration does not guarantee healthy measurements. Rollback is unavailable. The UI and API both reject arbitrary operations, changed parameters and reinjection as rollback.

| Target | Distinctive observation required | Additional recovery check |
|---|---|---|
| database | Pool utilization ≥90% | Pool below 80% |
| checkout | CPU ≥90% | CPU below 80% |
| product | Memory ≥90% | Memory below 80% |
| gateway | Steady profile above 11 requests per second, the normal upper bound | Back to at most 11 requests per second |

Require exactly one signature. The same service must be the unambiguous leading candidate in the active correlated episode matching the incident's source key, with no missing corroboration or competing failing dependency. Demand fresh, complete current measurements for all 11 services, target health degraded, latency ≥100 ms, errors ≥5%, score at or above its own threshold and a matching error log and failed span in the current trace. The snapshot must exist. A contrary or uncertain operator assessment blocks the proposal. Impact may include only that service and callers on the topology. Ambiguous latency, low confidence, missing scores, application incidents and resolved or closed records abstain.

The server selects the matching original simulator guide by its catalog tag. It preserves the edition, passage offsets and excerpt. A saved briefing for the same scoped snapshot may supply an additional candidate citation. Its mode and report ID appear separately. The digest excludes the briefing. Generated highlights, retrieved instructions, log text, private guide edits, model scores and forecasts have no command authority. The simulator's active scenario and origin are consulted **only after** deriving the evidence-based hypothesis, as a veto against a mismatched target, a different episode or natural expiry at the next step. The generator is also the source of the thresholds and test cases. Relevance on these examples cannot establish diagnostic accuracy elsewhere.

## Decision and execution

```mermaid
stateDiagram-v2
    [*] --> proposed
    proposed --> awaiting_approval
    awaiting_approval --> approved
    awaiting_approval --> rejected
    awaiting_approval --> expired
    awaiting_approval --> cancelled
    approved --> expired
    approved --> cancelled
    approved --> executing
    executing --> failed
    executing --> verifying
    verifying --> failed
    verifying --> succeeded
```

The GET preview describes a recommendation or the reason for abstention. The server records proposed and awaiting approval together on request. Approval never calls the simulator. Owner, administrator and the visitor in their own demo may review and release. Engineers can request deterministic review, cancel their own pending submission and collect evidence. Viewers can read scoped operational history. The separate workspace security ledger remains owner/admin only. The release requester must still be the original eligible approver. Identity, expiry, membership, state, current incident revision, proposal revision, scoped digest, evidence, run control, resource headroom and exclusion are checked on the server. Another simulator change invalidates the approval. The original Monitoring controls remain available under the simulator permission.

The reviewed digest covers canonical sorted JSON including the policy version, workspace, run, target, incident, revision, capture IDs, measurements, action and effect. The reviewer also supplies the specific proposal ID and its current revision. A proposal expires 90 seconds after the source receipt. Approval can shorten that to 45 seconds from the decision. The earlier limit wins. A stale proposal must be cancelled or expire before another request. Cancellation is allowed before dispatch. No cancellation interrupts a committed or executing transaction. Expired proposals remain visible, with expiry recorded on the next applicable write. No timer changes the simulator.

## HTTP operations

Begin at `/api/v1/workspaces/{wid}/environments/commerce/incidents/{iid}/remediations`. Bearer credentials, ordinary 4 KiB bodies, origin validation, 120 ordinary requests per peer per minute, two analysis slots, explicit SQL deadlines and no-store responses carry forward. All bodies forbid extra fields. [Pydantic types](../../backend/app/remediation/models.py)

| Operation | Body | Success |
|---|---|---|
| GET collection | None | 200 with run version, checked time, policy ID, decision, reason, required approval, permissions, preview, optional source link, active verification and up to eight complete records. No simulator mutation. |
| POST collection | UUID request_key, digest of reviewed content, action commerce.restore | 201 with the stored proposal and history |
| POST /{proposal_id} | UUID request_key, 64 lowercase hex digest, strict integer revision, operation, reason of 4–512 characters | 200 with the authoritative record. Inspect state and failure category even after a 200. |

Decision operations are `approve`, `reject`, `cancel`, `release` and `verify`. The native API follows the incident API’s request_key body convention. The same scoped key and command fingerprint return the original record at its **current** state. Reuse for a different command, actor or resource fails. Changed revisions or digests return 412, unsupported fields and operations 422, invalid state and policy conflicts 409, hidden scope 404, denied roles 403 and expired identity 401. Throttling returns 429. Transient database errors or SQL deadlines return 503. Refresh after uncertain delivery and reconcile before retrying. Only replay the exact key and payload. Client mutation retries are disabled.

## Read admission and retry

The incident, timeline and remediation review can all be stale on tab return. The [incident client](../../frontend/src/features/incidents/data.ts) admits at most two concurrent incident GETs per tab, skips cancelled work before dispatch and isolates failures to the affected query. All active views can refresh. No write is queued or replayed by this mechanism. A separate browser tab can still compete. The server remains authoritative across clients and operations. A full evidence semaphore returns HTTP 429 with `X-Incident-Reason: query_capacity` and `Retry-After: 1`. A rejected read carries no approval and cannot establish an execution outcome. [Retry guidance](../portfolio/demo-script.md#interrupted-recovery)

## Persistence and failure boundaries

[Migration 0009](../../backend/migrations/versions/0009_remediation.py) adds an incident-scoped projection with immutable proposal content plus an append-only event relation with scoped foreign keys, ordered revisions, unique request keys and a unique state per proposal. A partial unique index excludes concurrent active work on a run. The projection update checks prior state and version. The verifying event is the unique effect receipt. It records attempt UUID, effect version and handler duration. Every transition includes an actor, microsecond wall timestamp, request reference, digest and reason, plus applicable policy, failure or measurement fields. Security receipts share the transaction. The immutable operational record is distinct from the restricted security ledger. Database administrators can change stored data outside these guarantees.

The release transaction uses the existing immediate SQLite lock. A savepoint encloses the normal simulator restore, telemetry admission, detection, forecasts and incident promotion. A known conflict, capacity denial or two-second executor timeout rolls back that work and records failure. Unexpected database failure rolls back the enclosing transaction and leaves no partial receipt. A retry after commit returns the receipt. Before commit the same approval can be retried only while still valid. No automatic loop or compensation follows a failure. Only the simulator executor constructs the command. It has no generic shell, URL, arbitrary script or credential input.

A workspace can retain 128 proposals with eight per incident. The SQL reads are bounded by these limits, 120 run steps and the existing investigation window. A conservative revision guard reserves space for incident history. The 12,000 per workspace and 60,000 total telemetry caps stay in effect. The preflight checks room for all three intervals. Later concurrent consumption can still block observation. The UI reports the constraint without disclosing other tenants' counts. Demo expiry and incident removal cascade to the journal. Source event IDs can outlive seven-day raw retention. Owner data belongs in ignored backups. Downgrade removes both remediation relations and must be rehearsed only on disposable copies. A backup restores data that a schema downgrade cannot recover. Both new relations enable default-deny PostgreSQL RLS. The supported local worker uses SQLite.

## Recovery

At release the simulator closes the fault, advances one step and inserts the first post-action sample. Normal version-checked ticks supply the next two. The browser requests them at 5.5-second intervals while visible, with a finite two-request collection. A return visit can resume with **Collect observations**. GET evaluates the latest observations. An authorized verify command recomputes and records the outcome. Verification expires after 120 wall seconds and can also fail earlier due to stale receipts. There is no timer-based success.

For each of the latest three consecutive post-action intervals require complete metrics, health and a scored detector point for every commerce service. Each receipt must be from the attempt or later, no more than 30 seconds old and no later than the server's clock. Event time must be after the pre-action measurement. Non-tick control changes, missing samples, stopping too early and new faults disqualify the window. The target and implicated callers must be healthy and below their own score thresholds with latency below 100 ms, errors below 5%, positive demand and CPU, memory and applicable pool below 80%. The gateway rule also checks steady demand. The incident service must independently return verified recovery for the original group.

| Observation | Recorded result |
|---|---|
| Fewer than three fresh complete intervals and collection still possible | Verifying, pending |
| All criteria pass | Succeeded, verified |
| Some service checks pass or the target improves, while full criteria fail | Failed, partial |
| No implicated service passes and the target stays unhealthy | Failed, not verified |
| Missing or stale readings, control conflict, timeout or capacity barrier | Failed, unavailable |

Success records the before and after measurements, implicated health references and incident timeline entry. The incident service alone changes incident status, requiring a new revision check and fresh evidence at resolution. A prior verified outcome is historical evidence. [Decision and limits](../../SECURITY.md) · [Evaluation and walkthrough](../portfolio/demo-script.md)
