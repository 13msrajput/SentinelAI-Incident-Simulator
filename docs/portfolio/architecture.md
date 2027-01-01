# Following a database incident through SentinelAI

[Project](../../README.md) · [Case study](project-case-study.md) · [Run the demo](demo-script.md) · [Design choices](../../ARCHITECTURE.md)

These are logical boundaries. Boxes inside the worker share one Python process. A five-second interval measures simulator time. Authentication, deadlines and operator decisions use wall time.

## 1. Components and trust boundaries

```mermaid
flowchart TB
    UI["React console"] -->|"Guest capability or access token"| Gate
    UI -->|"Optional private sign-in"| ID["Supabase Auth"]
    subgraph Worker["One FastAPI worker"]
      Gate["Request limits, identity and workspace authorization"] --> Ops["Ingest and simulate"]
      Gate --> Cases["Incident and investigation services"]
      Gate --> Actions["Proposal and release policy"]
      Ops --> ML["Detector and outlook inference"]
      ML -->|"Detector evidence"| Cases
      Actions -->|"Approved simulator command"| Ops
    end
    Gate --> DB[("Scoped relational store")]
    Ops --> DB
    Cases --> DB
    Actions --> DB
    ID -->|"Issuer keys and user confirmation"| Gate
    Pins["Three pinned JSON exports"] --> ML
    Cases -.->|"Private highlight selection"| Local["Loopback Ollama"]
```

The eleven services are logical producers. One worker can commit a tick, its scores and the resulting incident changes together. The trade-off is contention during expensive reads and serialized writes. Nothing here assumes a background worker or an always-running clock. [Process design](../../ARCHITECTURE.md) · [Native consistency](../../SECURITY.md)

## 2. Telemetry admission

```mermaid
flowchart LR
    Tick["Visible operator tab"] -->|"Expected run version"| Sim["Seeded commerce batch"]
    File["Private application CSV or JSON"] --> Parse["Bounded adapter"]
    Sim --> Check["Scope, schema, units, links"]
    Parse --> Check
    Check --> Safe["Redact and canonicalize"]
    Safe --> Match{"Same event key?"}
    Match -->|"Same content"| Dup["Duplicate receipt"]
    Match -->|"Different content"| Fail["Reject batch"]
    Match -->|"New"| Quota{"Capacity and integrity"}
    Quota -->|"Fail"| Fail
    Quota -->|"Pass"| Save[("Atomic event writes")]
    Save -->|"Commerce tick only"| Score["Scoring in the transaction"]
    Save --> Read["Scoped window queries"]
```

The decision tree illustrates a row within an atomic batch. A single conflicting row prevents partial acceptance. A private import cannot enter the training corpus. The native event ceilings are 12,000 per workspace and 60,000 per store. A quota refusal preserves the last committed version. [Ingestion](../architecture/telemetry.md) · [Simulator](../architecture/simulator.md)

## 3. Anomaly detection

```mermaid
flowchart TD
    Fit["Offline healthy training rows"] --> Forest["Fit two Isolation Forest sizes"]
    Forest --> Val["Validation comparison with four statistical rules"]
    Val --> Lock["Freeze threshold and release"]
    Lock --> Test["Held-out evaluation"]
    Lock --> Pin["Reviewed JSON and dataset digest"]
    Pin --> Load{"Verified at startup?"}
    Load -->|"No"| Off["Detection unavailable"]
    Load -->|"Yes"| Score["32-tree scoring"]
    Obs["One service interval"] --> Full{"Five valid measurements?"}
    Full -->|"No"| Gap["Abstain"]
    Full -->|"Yes"| Score
    Score --> Cut{"Score at least 0.651411228?"}
    Cut -->|"Yes"| Hit["Hit with source evidence"]
    Cut -->|"No"| Quiet["Scored below threshold"]
```

The offline branch describes the original experiment. Fresh installations verify the existing exports. A score measures unusualness. It cannot identify the initiating dependency by itself. [Features](../../backend/app/detection/features.py) · [Model card](../ml/model-card.md)

## 4. Dependencies, traces and origin ranking

```mermaid
flowchart LR
    G["Gateway"] --> C["Checkout"]
    C --> P["Payment"]
    C --> I["Inventory"]
    P --> D["Database"]
    I --> D
    D -.->|"Reverse reachability"| Callers["Potentially affected callers"]
    Hits["Qualified detector hits"] --> Join["Failed spans on adjacent services in the same trace"]
    Join --> Group["Components linked by overlap within 10 s"]
    Callers --> Rank["Rank candidates in each group"]
    Group --> Rank
    Rank --> State["Ranked, uncertain or insufficient"]
    State -->|"Ranked or uncertain"| Snap["Incident and evidence snapshot"]
```

Solid arrows on the left are a subset of caller → dependency edges. Span pairs must match workspace, environment, run and trace. Reverse breadth-first traversal uses a visited set and depth eight. Potential exposure remains distinct from measured health. Candidate support includes local saturation, timing and error evidence. A rival anomalous dependency reduces the score. [Algorithm, timing and uncertainty](../architecture/investigation.md) · [Incident source identity](../architecture/incidents.md)

## 5. Cited investigation

```mermaid
sequenceDiagram
    actor Person as Operator
    participant API as Investigation API
    participant DB as Workspace store
    participant L as Local selector
    Person->>API: Prepare from an incident revision
    API->>DB: Authorize and capture the source snapshot
    DB-->>API: Evidence and permitted guide editions
    API->>API: Rank TF-IDF passages and construct cited claims
    Person->>API: Generate report
    opt Requested and enabled for a private operator
        API->>L: Bounded numbered findings outside write transaction
        L-->>API: Proposed highlight indices or failure
        API->>API: Validate indices or use labeled fallback
    end
    API->>DB: Recheck authorization and job state before saving
    DB-->>Person: Saved report, mode, uncertainty and sources
```

The sequence summarizes work across preparation and finish. Cancellation or lost authorization blocks a late result. The model can select up to three existing findings. It has no approval or execution interface. [Investigation contract](../ai/investigations.md) · [Hostile text](../ai/investigations.md)

## 6. Forecasts, warnings and drift

```mermaid
flowchart LR
    Tick["Accepted commerce interval"] --> Win{"Six contiguous samples?"}
    Win -->|"No"| Wait["Insufficient history"]
    Win -->|"Yes"| V["43 causal inputs"]
    Active["Verified workspace release"] --> Risk
    V --> F["Per-metric forecasts at 5 s and 10 s"]
    V --> Risk["Traffic tree and latency prior"]
    Risk --> Policy["Crossing check and 15 s quiet period"]
    F --> Store[("Saved service points")]
    Policy --> Store
    Store --> Drift["Feature and score comparison"]
    Store --> Future["Join two later observations when available"]
    Future --> Loss["Realized loss and drift review"]
    Owner["Owner decision and audit"] -->|"Validate, promote or roll back"| Active
```

Only a new advance generates a point. Drift is computed on reads. No alert initiates training, deployment or remediation. The two pressure policies share probability estimates and differ in warning cutoffs. [Prediction contract](../architecture/prediction.md) · [Drift thresholds](../architecture/prediction.md)

## 7. Human decision and recovery

```mermaid
flowchart TD
    E["Fresh incident, topology, target evidence and original guide"] --> P{"Policy eligible?"}
    P -->|"No"| Abstain["Explain denial"]
    P -->|"Yes"| Dry["Dry run and request review"]
    Dry --> Review["Awaiting approval"]
    Review -->|"Reject, cancel or expire"| End["No effect"]
    Review -->|"Bound decision"| Approved["Approved"]
    Approved -->|"Same approver releases"| Gate{"Recheck role, time, digest, revisions and run"}
    Gate -->|"Invalid"| End
    Gate -->|"Valid"| Exec["One simulator restore and unique effect receipt"]
    Exec --> Verify["Three complete five-second observations and incident checks"]
    Verify -->|"Incomplete or unhealthy"| Open["Keep incident open"]
    Verify -->|"Verified"| Ready["Recovery evidence available"]
    Ready -->|"Separate operator command and fresh checks"| Resolve["Resolved"]
    Resolve --> Review2["Postmortem and closure"]
```

The diagram groups no-effect paths by outcome. The policy uses simulator control state only as a final veto after deriving the hypothesis. The earlier of the 90-second evidence deadline and 45-second approval window wins. Duplicate release keys replay a receipt. Ending a disturbance has no inverse. [Exact states, expiry and failure semantics](../architecture/remediation.md)

## 8. Identity, storage and tenant scope

```mermaid
flowchart TB
    Guest["Expiring guest capability"] --> Session["Resolve identity"]
    JWT["Private token"] --> Auth["Issuer, signature, audience, times and provider confirmation"]
    Auth --> Session
    Session --> Grant{"Current membership, resource and role?"}
    Grant -->|"No"| Deny["Reject or hide resource"]
    Grant -->|"Yes"| Tx["Scope every nested read and write"]
    Tx --> Native["SQLite snapshot reads or immediate transactions"]
    Tx --> PG["Rehearsal PostgreSQL transaction-local workspace and RLS"]
    Native --> Domain[("Events, incidents, citations and decisions")]
    PG --> Domain
    Tx -->|"Protected mutation in same transaction"| Audit[("Security receipt")]
    Admin["Authorized owner or administrator"] -->|"Scoped audit read"| Audit
```

These are alternative database profiles. Application authorization applies to both. PostgreSQL adds operational row policies and separate migration and serving roles. A compromised service login could change its own context. An isolated guest has operational history but cannot open the private security ledger. [Permissions](../../SECURITY.md) · [PostgreSQL limits](../../SECURITY.md)

## 9. Distribution and execution

```mermaid
flowchart TB
    subgraph Native["Windows · local execution"]
      Browser["Browser"] --> Vite["Vite 5173"]
      Vite -->|"Loopback proxy"| API["FastAPI 8000"]
      API --> DB[("Disposable SQLite or private installation")]
    end
    subgraph Lab["Docker rehearsal only"]
      Monitor["One-off probe sharing API namespace"] --> Worker["Non-root worker"]
      Worker --> PG[("Isolated PostgreSQL")]
      Migrate["Separate migration login"] --> PG
    end
    subgraph Replay["Public read-only portfolio"]
      Fixture["Three synthetic runs with a scripted reviewer"] --> Export["Sanitized projection and manifest"]
      Export --> Build["Dedicated Vite build"]
      Build -->|"Static files and response headers"| Host["Vercel static origin"]
      Host --> Viewer["Browser cursor, local fonts and recorded evidence"]
    end
```

The public browser has no connection to the other two profiles. The build consumes a checked-in projection. Raw fixtures, model files, database and identity configuration stay outside the site. A working static replay cannot establish multi-tenant backend availability. [Build contract](../../REPRODUCING.md#static-replay) · [Hosting limits](../../SECURITY.md#hosting-limits)
