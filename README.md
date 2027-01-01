# SentinelAI

[Explore the recorded demo](https://sentinelai-replay.vercel.app/) · [Run locally](REPRODUCING.md) · [Architecture](docs/portfolio/architecture.md) · [Case study](docs/portfolio/project-case-study.md) · [Security](SECURITY.md)

Payment is slow and inventory requests are failing. Which dependency should the on-call engineer check first?

SentinelAI is an incident investigation simulator for an eleven-service commerce system. The console links metrics, logs and spans to ranked explanations. An operator can inspect the evidence, approve one narrowly scoped simulator action and verify its effect.

[![Database pool exhaustion in the recorded demo at 01:20. Pool utilization is 94.88% and twelve requests failed.](docs/testing/evidence/m13/replay-desktop.png)](https://sentinelai-replay.vercel.app/)

*Recorded simulator replay at 01:20. Open the database case, follow the acquisition timeout into Traces and compare database with its callers in Topology.* [Mobile view](docs/testing/evidence/m13/replay-mobile.png)

## Two ways to explore

| Experience | What you can do | Boundary |
|---|---|---|
| [Recorded demo](https://sentinelai-replay.vercel.app/) | Navigate three recorded cases covering database, CPU and memory pressure. Inspect measurements, citations and the recovery sequence. | Static site with a scripted reviewer. No login, live inference, backend or execution. |
| [Local application](docs/portfolio/demo-script.md) | Start a seeded guest run, inject a fault, investigate it and decide whether to restore traffic. | One local API worker, SQLite and expiring guest access. Real infrastructure is outside the action set. |

## How the evidence leads to a decision

```mermaid
flowchart LR
  SIM[Seeded simulator] --> ING[Telemetry admission]
  ING --> DET[Isolation Forest]
  ING --> P[Forecasts and warnings]
  DET --> G[Trace and dependency ranking]
  G --> I[Incident snapshot]
  I --> R[Cited report]
  I --> D[Policy and dry run]
  D --> A[Review and approval]
  A --> E[Explicit release]
  E --> SIM
  SIM --> V[Recovery measurements]
  V --> C[Separate resolution decision]
```

At 01:20 in the [database recording](frontend/portfolio/evidence/database_pool_exhaustion.json), 12 of 54 requests failed. A connection acquisition timeout and 94.88% pool utilization point to the database. The dependency graph shows how that failure could also affect inventory and payment.

The native console below shows a separate simulator run. Its inspector ranks the database first (6.16), followed by inventory (3.82) and payment (3.09). The score orders hypotheses. It cannot establish causality. [See how ranking works](docs/architecture/investigation.md#correlation-and-ranking-v1)

![Native console showing eight degraded services and the database ranked first](docs/testing/evidence/m10/after/topology-1440.png)

- **Console** · React, strict TypeScript, Vite, TanStack Query and SVG. [Entry point](frontend/src/app/App.tsx)
- **API** · FastAPI, Pydantic, SQLAlchemy and Alembic. The worker checks session, role, workspace and revision before a decision. [Architecture and contracts](ARCHITECTURE.md)
- **Investigation** · TF-IDF retrieves scoped runbook passages. A deterministic report links findings to sources. An optional loopback model can select existing highlights. [Evidence boundary](docs/ai/investigations.md)
- **Recovery** · The only executor ends a matching simulated disturbance. Approval, release, three consecutive five-second recovery observations and resolution are separate events. [Policy](docs/architecture/remediation.md)

## What the experiments measured

All results below use synthetic data. The tasks have different denominators.

| Task | Result | Principal limitation |
|---|---|---|
| [Interval detection](docs/ml/model-card.md) | Precision 0.947, recall 0.958, F1 0.952 across 16 held-out runs | Only 14 of 28 run-wide alert starts matched distinct injections. |
| [Origin ranking](docs/ml/evidence/investigation/held-out.json) | 30/30 injected origins ranked first at a fixed cutoff, compared with 14/30 for the largest detector score | Fault propagation and ranking share a graph. |
| [Report checks](docs/ai/briefing-results.json) | 58/58 claims passed source checks across four fixtures | This measures support for the claims. Human usefulness remains unmeasured. |
| [Predictive warnings](docs/ml/predictive-model-card.md) | Both releases missed all 58 abrupt latency onsets | Neither latency classifier passed validation. Low average loss concealed the missed events. |

## Start on Windows

Use a fresh directory with 64-bit Python 3.12, Node 24.16.0 and npm 12.0.2. [Install from the locks](REPRODUCING.md#install), verify the model files, then run `.\scripts\start-api.ps1` and `.\scripts\start-web.ps1` in separate PowerShell windows. On the [local sign-in page](http://127.0.0.1:5173/auth/login) select **Enter demo workspace → Open operational overview → Start traffic**. The default demo needs no account or model download.

[Walk through the database case](docs/portfolio/demo-script.md) · [Run the tests and builds](REPRODUCING.md#tests) · [Refit the models](REPRODUCING.md#offline-experiments) · [Preview the static site](REPRODUCING.md#static-replay)

## Limits and next experiments

A rapid second demo can hit a shared rate limit. Leaving recovery review early can cancel the final verification write. Wait for both **Succeeded** and **Recovery · Verified**. [Observed failure paths](docs/portfolio/demo-script.md#interrupted-recovery)

The full service has no verified public hosting profile. Priorities include independent incident labels, unfamiliar dependency graphs, concurrent visitors under constrained resources and independent screen-reader testing. No production accuracy, adoption or time savings are claimed.

## Rights

All rights reserved by the respective owners. The [project rights statement](LICENSE) grants no public reuse license. [Third-party components](THIRD_PARTY.md) retain their own terms.
