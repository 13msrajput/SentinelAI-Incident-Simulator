# Commerce simulator v1

A run starts with one normal five-second service interval and one sampled distributed request. The seed, virtual step and traffic profile control values. Run-scoped IDs isolate independent replays. Use a common run ID and starting clock to replay identical documents, or align independent runs by seed and step to compare values. Steady, periodic burst and compressed diurnal traffic profiles vary interval counts. Ordinary requests have jittering service latency, CPU, memory, successful responses and occasional background errors.

Gateway calls auth, user, product, cart and checkout. Auth calls cache and database. User calls database. Product calls cache and inventory. Cart calls cache. Checkout calls payment, inventory and notification. Payment and inventory call database. One sampled request represents one parent for a shared dependency, including gateway → checkout → payment → database. Sibling spans may overlap. Each parent encloses its children. Other entries in the service graph describe possible dependency paths beyond this one sampled trace.

| Scenario | Origin | Distinguishing observation |
|---|---|---|
| cpu_saturation | checkout | Elevated service CPU |
| memory_pressure | product | Elevated working-set utilization |
| database_pool_exhaustion | database | Pool above 94% and connection acquisition timeout |
| database_query_latency | database | Delayed query response |
| database_deadlocks | database | Rolled-back transaction and failed requests |
| api_timeout | gateway | Request deadline exceeded |
| downstream_failure | inventory | Inventory lookup unavailable |
| authentication_failure | auth | Session validation unavailable |
| cache_degradation | cache | Slow cache lookup |
| payment_failure | payment | Processor declined the request |
| traffic_spike | gateway | Elevated arrival counts across the workload |
| rate_limit_exhaustion | gateway | Rejected request quota |
| deployment_regression | checkout | Release event accompanies errors |
| network_latency | payment | Delayed upstream response |
| cascading_failure | database | Failed dependent operations across the caller graph |

Affected services are the origin and transitive callers. Affected intervals have increased latency and error counts. The fault's selected origin metric and log expose the scenario-specific symptom. These are deliberately simplified synthetic signatures. Capacity pressure is calculated in memory without consuming the corresponding host resource.

A run ends at 120 advances, by operator stop, or at expiry. A pause preserves the virtual clock. Returning to a running operator view advances it on demand. Hidden tabs skip ticks. Reset closes the old run and starts a new run with the same seed and pattern. Stop preserves the last observed evidence. Restore emits the next healthy interval immediately. Otherwise the fault clears after the configured number of steps and resumes the seeded baseline. Stopping during a fault closes its label without recording a recovered interval. At most one run is active in a workspace and one fault is active in a run.

The evaluator manifest records the scenario key, seed, profile, origin, affected services, symptom, severity, planned length and actual exclusive end step when closed. Virtual event time equals UTC start plus step × 5 seconds. SQLite commits the clock, fault history and observation batch together. Operator actions carry the request ID in the security audit. Session revocation and demo expiry are checked before every admission.

## Try the acceptance case

1. Open account access and enter a demo workspace. Choose **Open operational overview**. Commerce is labeled simulated. An unused demo starts empty.
2. Leave seed **42** selected and choose **Start traffic**. After two or more points appear, choose **database** under Service. Open **Pool utilization**. Select **Show values** for keyboard-accessible samples.
3. Under Simulator control, choose **database pool exhaustion** and **Activate fault**. Inspect the database and affected callers under Service health. Select **error** under Severity and expand a timeout log. Compare its trace and span IDs, measured duration and template counts. **Pause** holds this evidence for inspection.
4. Choose **Resume** if paused, then **Restore traffic** or wait for the displayed fault interval to end. Database health returns to healthy. Choose **Stop**. The error remains in the selected time window. Increase the time range to inspect older observations.
5. A private owner, administrator or engineer can download observation pages or the run manifest in **Import and export**. Select Application to import a small JSON or CSV file. The demo expires after 30 minutes.

Session credentials live in browser memory. Reloading the tab requires fresh access. The terminal startup commands are in the [setup guide](../../REPRODUCING.md).
