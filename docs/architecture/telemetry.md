# Telemetry schema and API

Schema version 1 names two environments. `commerce` accepts the server's seeded simulator. `application` accepts observations supplied by a verified private operator for `sentinel-api` or `sentinel-web`. Application input is operator-reported provenance. The actual API's redacted request logger remains independent. Opening the application environment begins with an empty view until data is ingested.

## Simulator capacity

Commerce catalog responses and successful start and control responses include `capacity` with workspace event slots `remaining`, ordinary `tick` cost (89) and `start` cost (90). Application catalogs have null capacity. Five common metrics, health, a log and a span per service plus a database pool metric make an ordinary interval. Starting adds a deployment. A fault activation can add a marker and another deployment. The authorized server counts actual new events inside the transaction. Clients use capacity to avoid impossible starts, resets and ticks. Pause and stop remain available at the ceiling. A reset consumes another start.

The workspace cap is 12,000 events shared across runs and environments. A separate 60,000-event ceiling applies to the store. HTTP 429 carries `X-Incident-Reason` with `telemetry_workspace`, `telemetry_storage` or `simulation_runs` (64 per workspace). The server exposes no global occupancy. None promises a one-minute retry. Only request-rate throttling uses `request_rate` with a 60-second delay here. Retention sweeps every minute, removing up to 500 events and 32 runs older than seven days. Use **Refresh** after expiry or a fresh isolated demo when the workspace is full. No automatic eviction of unexpired history.

## Event envelope

| Field | Wire representation and meaning |
|---|---|
| event_id, workspace_id | UUIDs. Membership is resolved from the bearer. The supplied workspace must match the authorized route. |
| environment_id, service_id | Registered environment and known service key. A simulated record also carries its producing run_id. |
| occurred_at | Offset-aware timestamp normalized to UTC. Persistence also records integer UTC occurrence microseconds and receipt seconds. The input window is seven days back through five minutes ahead. |
| severity | info, warning, error or critical |
| trace_id, span_id | Lowercase nonzero hexadecimal IDs of 32 and 16 digits. A span requires both. Native log and metric links may omit them. correlation_id is an optional UUID. |
| attributes | Up to twelve bounded strings. Only component, transport and version survive normalization. Messages, operation names and retained attributes are screened for credential patterns and control characters. |
| payload | A discriminated metric, log, span, health, deployment, incident or simulator fault observation. Incident events represent ingested notices. The incident service manages the lifecycle separately. |

A metric has name, finite nonnegative value and unit. Each request_count and error_count measures requests over five seconds. latency_mean is the arithmetic mean request latency in ms for a service interval. cpu_utilization, memory_utilization and pool_utilization range from 0 to 100 percent. A log or notice supplies message. A span supplies operation, duration_ms, optional parent_span_id and status (ok, error or unset). Large strings, invalid units and unknown fields fail validation. An external parent can arrive later.

The overview sums counts per bucket and averages sampled gauges and interval latency means. Throughput uses covered five-second intervals. Error percentage divides observed errors by observed requests. Missing values and zero denominators display a dash. A missing gauge stays missing. The health panel uses the latest service health event. Sorted event time, unique IDs and query-time aggregation allow late arrivals to revise the displayed window. The detection watermark and learned classifications belong to the detector.

## Native v1 operations

Prefix each path below with `/api/v1/workspaces/{workspace_id}`. Send the existing bearer and JSON content type for writes. All permissions are rechecked per request. Successful receipts and failures carry X-Request-ID. GET requests to protected endpoints use no-store.

| Method and suffix | Input and result |
|---|---|
| GET /telemetry/catalog | environment_id → allowed service names, supported scenarios and latest simulator state |
| POST /telemetry/batches | Object with events array of 1–100 validated application observations → accepted and duplicates. Conflicting content under an existing event ID fails the whole transaction with 409. |
| POST /telemetry/imports | format of json or csv and content string → same atomic receipt. JSON contains an events array. CSV contains one event_json column with a correctly CSV-quoted JSON object per row. |
| POST /telemetry/span-adapter | service_name and bounded spans array → same receipt. Extract the resource service.name and span entries before calling. Map traceId, spanId, optional parentSpanId, name, startTimeUnixNano, endTimeUnixNano and optional status.code (0/1/2). Nanotimes are decimal strings. ID replay is stable. This is a selected-field adapter. Native OTLP resource envelopes, gRPC, protobuf, links, attributes and exporter discovery are outside this interface. |
| POST /simulation-runs | seed and pattern → 201 with run, step and version |
| POST /simulation-runs/{run_id} | action and current version. Fault also takes scenario and duration of 1–12 steps. Commands include tick, pause, resume, stop, reset, fault and restore. Version conflict returns 412. |
| GET /overview or /metrics | environment_id, optional run_id/service_id and minutes (1–1440, API default 15) → bounded UTC buckets, per-service measures, latest health and freshness timestamp |
| GET /logs or /traces | Same scope plus severity, trace_id and cursor. Logs support literal case-insensitive search. Logs sort newest first. Spans sort chronologically. Pages contain up to 100 events. |
| GET /logs/{event_id}/context | Authorized redacted template, occurrences in adjacent 60-second windows ending at the log timestamp, matching span when available and service-window metric means |
| GET /telemetry/export | JSON page with items and next_cursor. Optional run_id, until (UTC end), service and features_only=true select chronological observations. Reuse the same filters and cursor for the next page. The UI downloads each page as an events envelope. |
| GET /simulation-runs/{run_id}/manifest | Authorized evaluator configuration, cadence, seed, version and fault intervals. Keep this file separate from observations. |

The UI limits uploads by file bytes and checks the encoded request before submitting. The API rejects bodies above 256 KiB and transfer-encoded bodies, caps concurrent native connections, and applies the bulk admission quota before validating events. Identity endpoints retain their original 4 KiB cap. The existing peer limit is 120 ordinary requests/minute and the dedicated bulk limit is 30/minute. Within-batch and cross-request duplicates have one effect after canonical redaction. Missing credentials return 401, disallowed capabilities 403, inaccessible objects 404, invalid inputs 422, oversized requests 413 and capacity limits 429. Busy storage can return 503. The application never evaluates log or import content.

The span adapter follows the upstream JSON field casing, hexadecimal identifiers and decimal nanosecond representation. Extract service.name as service_name and supply a flat spans array. [OTLP JSON encoding](https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding) · [OpenTelemetry span definition](https://github.com/open-telemetry/opentelemetry-proto/blob/main/opentelemetry/proto/trace/v1/trace.proto)

## Sample application record

Substitute the actual authorized workspace UUID and a recent offset-aware time for these example strings. Use a fresh event ID for each new observation.

```json
{
  "events": [{
    "event_id": "00000000-0000-4000-8000-000000000001",
    "workspace_id": "<current workspace UUID>",
    "environment_id": "application",
    "service_id": "sentinel-api",
    "occurred_at": "<recent UTC timestamp>",
    "severity": "info",
    "payload": {"type":"metric","name":"latency_mean","value":12.4,"unit":"ms"}
  }]
}
```

Imports are for application observations. The generator owns commerce provenance. For reproducible synthetic exports, stop the run and export its metrics and manifest independently. Health, fault notices and logs can reveal scenario information. Use the metric-only projection when assembling training features.
