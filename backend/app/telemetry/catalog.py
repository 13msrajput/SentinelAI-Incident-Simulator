"""Version 1 commerce topology and evaluator-only scenario catalogue."""

DEPENDENCIES = {
    "gateway": ("auth", "user", "product", "cart", "checkout"),
    "auth": ("cache", "database"),
    "user": ("database",),
    "product": ("cache", "inventory"),
    "cart": ("cache",),
    "checkout": ("payment", "inventory", "notification"),
    "payment": ("database",),
    "inventory": ("database",),
    "notification": (),
    "database": (),
    "cache": (),
}

# Metric values represent one five-second interval for one service.
UNITS = {
    "request_count": "requests",
    "error_count": "requests",
    "latency_mean": "ms",
    "cpu_utilization": "%",
    "memory_utilization": "%",
    "pool_utilization": "%",
}

# Each tuple defines an origin, observed symptom and a feature elevated at the origin.
SCENARIOS = {
    "cpu_saturation": ("checkout", "Worker CPU saturation", "cpu_utilization"),
    "memory_pressure": ("product", "Working set under pressure", "memory_utilization"),
    "database_pool_exhaustion": (
        "database",
        "Connection acquisition timed out",
        "pool_utilization",
    ),
    "database_query_latency": ("database", "Query exceeded latency budget", "latency_mean"),
    "database_deadlocks": ("database", "Transaction rolled back after deadlock", "error_count"),
    "api_timeout": ("gateway", "Request deadline exceeded", "latency_mean"),
    "downstream_failure": ("inventory", "Inventory lookup unavailable", "error_count"),
    "authentication_failure": ("auth", "Session validation unavailable", "error_count"),
    "cache_degradation": ("cache", "Cache lookup delayed", "latency_mean"),
    "payment_failure": ("payment", "Payment processor declined request", "error_count"),
    "traffic_spike": ("gateway", "Request arrival rate elevated", "request_count"),
    "rate_limit_exhaustion": ("gateway", "Request quota exhausted", "error_count"),
    "deployment_regression": ("checkout", "New release returned errors", "error_count"),
    "network_latency": ("payment", "Upstream response delayed", "latency_mean"),
    "cascading_failure": ("database", "Dependent operations failed", "error_count"),
}


def affected_services(origin: str) -> list[str]:
    affected = {origin}
    while True:
        callers = {s for s, deps in DEPENDENCIES.items() if affected.intersection(deps)}
        if callers <= affected:
            return sorted(affected)
        affected.update(callers)
