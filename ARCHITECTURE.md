# System architecture

[Back to SentinelAI](README.md) · [Nine component and sequence diagrams](docs/portfolio/architecture.md) · [Experimental design](docs/portfolio/project-case-study.md)

The operational unit is one FastAPI process and one database. Eleven simulated services share that worker. A single transaction can validate the run version, append observations, score them and update an incident. The compromise is contention during writes and limited throughput. The static replay runs independently in a browser.

## Follow a request

1. The [console](frontend/src/app/App.tsx) selects a workspace, environment and time window. A visible view advances virtual time. Returning to a tab reconciles the saved run before further changes.
2. [Identity](backend/app/identity/access.py) resolves the principal and current permissions. The [database boundary](backend/app/db.py) separates bounded snapshot reads from writes. The browser cannot supply its own authority.
3. [Simulator control](backend/app/telemetry/simulator.py) checks the expected version and remaining capacity. [Admission](backend/app/telemetry/storage.py) redacts and validates observations. Private application imports use a separate path.
4. [Detection](backend/app/detection/online.py) and [prediction](backend/app/prediction/online.py) score only eligible commerce data. Background training is unnecessary. The [registry](backend/app/prediction/registry.py) reads a pinned evaluation ledger and validates data-only artifacts.
5. [Correlation](backend/app/investigation/correlation.py) joins errors, resource pressure and spans. [Incident history](backend/app/incidents/store.py) preserves source fields for the reviewed revision. Late observations can change a reconstructed window without rewriting that snapshot.
6. [Investigation](docs/ai/investigations.md) prepares a cited report inside the authorized scope. Optional local inference happens outside the write transaction. Saving requires a fresh authorization check and a still-active job.
7. [Policy](backend/app/remediation/policy.py) derives eligibility independently of the report. The [executor and journal](backend/app/remediation/store.py) bind one action to one run. An idempotent replay returns the previous receipt. Fresh evidence is required for recovery and incident resolution.

## Interfaces and storage

| Area | Contract | Failure to exercise |
|---|---|---|
| Process | [Probe OpenAPI subset](docs/architecture/health.openapi.json) | Missing migration leaves readiness unavailable |
| Ingestion | [Event envelope and quotas](docs/architecture/telemetry.md) · [Simulator](docs/architecture/simulator.md) | Conflicting duplicate rejects the batch |
| Analysis | [Detector](docs/architecture/detection.md) · [Trace timing and graph ranking](docs/architecture/investigation.md) | Incomplete measurements, cycles and missing parents |
| Decisions | [Incident lifecycle](docs/architecture/incidents.md) · [Restore state machine](docs/architecture/remediation.md) | Replaced run, lost role, duplicate release or expired evidence |
| Model operations | [Prediction contracts](docs/architecture/prediction.md) | Untrusted or unavailable release, sparse drift evidence |

[Alembic revisions](backend/migrations/versions) own the schema. The PostgreSQL rehearsal adds [role policies](deploy/001_access.sql) and separates migration and serving access. A compromised serving login could set its own scope. The local projection does not establish safe multi-worker operation. See [security and hosting limits](SECURITY.md).

## Resource choices

The CPU target favors bounded JSON trees, lexical retrieval, paged reads and explicit simulation ticks. The API has two evidence read slots. The incident client coordinates concurrent refreshes, but two tabs can still compete for capacity. A measured recovery and a durable success receipt arrive separately. These trade-offs are visible in the [walkthrough](docs/portfolio/demo-script.md).
