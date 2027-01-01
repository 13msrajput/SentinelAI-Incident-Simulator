"""Original immutable simulator guides, explicitly available to each authorized workspace."""

from datetime import date
from uuid import NAMESPACE_URL, uuid5

from app.knowledge.retrieval import Document

# Title, service, distinguishing observation, differential check, recovery evidence.
GUIDES = {
    "database_pool_exhaustion": (
        "Database connection pool exhaustion",
        "database",
        "Connection acquisition timed out as pool utilization rose.",
        "Compare pool occupancy with database query latency. Follow the first "
        "failing database span back to its caller.",
        "Compare pool occupancy and acquisition errors across two complete intervals.",
    ),
    "database_query_latency": (
        "Database query latency",
        "database",
        "Queries exceeded their latency budget.",
        "Compare query duration with pool utilization. Inspect inventory and "
        "payment callers for delayed database spans.",
        "Check query latency against the pre-incident window and inspect the same callers.",
    ),
    "database_deadlocks": (
        "Database transaction deadlocks",
        "database",
        "A transaction rolled back after a deadlock.",
        "Check rollback logs and error counts. A long query alone does not "
        "establish lock contention.",
        "Verify that rollback logs stop and database errors return to baseline.",
    ),
    "api_timeout": (
        "Gateway request deadlines",
        "gateway",
        "Request deadline exceeded at the gateway.",
        "Follow the slow request into child spans. Check whether the gateway or its "
        "dependency was already delayed.",
        "Compare gateway latency and deadline logs before and after recovery.",
    ),
    "downstream_failure": (
        "Inventory dependency failure",
        "inventory",
        "Inventory lookup unavailable during a request.",
        "Inspect product and checkout spans that call inventory. Compare the "
        "inventory error rate with database observations.",
        "Verify successful inventory lookups and recovery in both callers.",
    ),
    "authentication_failure": (
        "Authentication service degradation",
        "auth",
        "Session validation unavailable in the authentication service.",
        "Compare auth error counts with cache and database timings in the same "
        "trace. Inspect only redacted logs.",
        "Check validation errors and gateway health across consecutive samples.",
    ),
    "cache_degradation": (
        "Cache lookup delays",
        "cache",
        "Cache lookup delayed while handling a read.",
        "Trace delayed cache reads from cart, product or auth. Compare service "
        "latency with caller timings.",
        "Verify cache lookup latency and check that callers recover.",
    ),
    "payment_failure": (
        "Payment processor declines",
        "payment",
        "Payment processor declined a request.",
        "Review payment error logs and the checkout payment span. Distinguish a "
        "decline from an upstream delay.",
        "Check for successful payment spans and fewer simulated declines.",
    ),
    "traffic_spike": (
        "Gateway traffic spike",
        "gateway",
        "Request arrival rate elevated at the gateway.",
        "Compare request counts over equal five-second intervals. Check downstream "
        "saturation before attributing the delay to demand.",
        "Verify request volume returns to baseline along with downstream latency.",
    ),
    "rate_limit_exhaustion": (
        "Gateway request quota exhaustion",
        "gateway",
        "Request quota exhausted for gateway traffic.",
        "Compare quota errors with request volume. Distinguish rejected requests "
        "from slow accepted requests.",
        "Check for successful requests and the disappearance of quota errors.",
    ),
    "deployment_regression": (
        "Checkout release regression",
        "checkout",
        "New release returned errors in checkout.",
        "Compare checkout errors and deployment observations in the same window. "
        "Timing alone cannot identify a faulty release.",
        "Inspect checkout errors and healthy service samples after simulator recovery.",
    ),
    "network_latency": (
        "Payment upstream network latency",
        "payment",
        "Upstream response delayed along the payment path.",
        "Compare payment span duration and database timing. Check for slow "
        "responses without a decline message.",
        "Compare payment timings with their baseline and inspect checkout latency.",
    ),
    "cascading_failure": (
        "Cascading database dependency failures",
        "database",
        "Dependent operations failed across database callers.",
        "Compare the first database evidence with inventory, auth and payment. "
        "Separate reachable services from observed failures.",
        "Check database and affected caller health for two complete samples.",
    ),
    "cpu_saturation": (
        "Checkout CPU saturation",
        "checkout",
        "Worker CPU saturation accompanied checkout delays.",
        "Compare checkout CPU utilization and latency with inventory and payment "
        "spans. High CPU by itself is insufficient.",
        "Inspect worker CPU and checkout latency across consecutive intervals.",
    ),
    "memory_pressure": (
        "Product service memory pressure",
        "product",
        "Working set under pressure in the product service.",
        "Compare memory utilization to product latency. Check cache and inventory "
        "spans for alternative causes.",
        "Verify working set utilization and service health return to baseline.",
    ),
}


def examples() -> dict[str, Document]:
    books = {}
    for fault, (title, service, symptom, inspect, verify) in GUIDES.items():
        body = (
            f"# Observable symptoms\n{symptom} Compare this symptom with the saved "
            "incident window.\n"
            f"# Diagnostic steps\n{inspect}\n"
            "# Preconditions and safety\nUse a commerce simulator incident with "
            "evidence from the same run. Record gaps before drawing conclusions.\n"
            f"# Recovery and rollback\n{verify} For a disposable simulation, an "
            "authorized operator can use Restore traffic. Record the previous "
            "scenario before changing it.\n"
            "# Escalation and follow-up\nIf signals disagree or recovery remains "
            "incomplete, record the conflicting source and ask the service owner to "
            "review the timeline."
        )
        books[str(uuid5(NAMESPACE_URL, "sentinel/runbook/" + fault))] = Document(
            title=title,
            service=service,
            category="runbook",
            tags=[fault],
            owner="Simulator operations",
            reviewed=date(2026, 12, 14),
            body=body,
        )
    return books
