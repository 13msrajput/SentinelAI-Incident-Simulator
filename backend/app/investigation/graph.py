"""Scoped caller → dependency graph and bounded reverse reachability."""

from collections import deque

from app.telemetry.models import Model


class Edge(Model):
    caller: str
    dependency: str
    declared: bool = False
    samples: int = 0
    errors: int = 0
    mean_ms: float | None = None
    first_us: int | None = None
    last_us: int | None = None


class Node(Model):
    service: str
    kind: str
    state: str
    observed_us: int | None = None


class Graph(Model):
    nodes: list[Node]
    edges: list[Edge]
    start_us: int
    end_us: int


def build_graph(
    declarations: dict[str, tuple[str, ...]],
    health: dict[str, tuple[str, int]],
    observations: list[Edge],
    registry: list[str],
    start_us: int,
    end_us: int,
) -> Graph:
    pairs = {(e.caller, e.dependency): e for e in observations}
    for caller, deps in declarations.items():
        for dep in deps:
            edge = pairs.setdefault((caller, dep), Edge(caller=caller, dependency=dep))
            edge.declared = True
    names = set(registry) | health.keys() | {s for pair in pairs for s in pair}
    nodes = []
    for s in sorted(names):
        state, timestamp = health.get(s, ("unknown", 0))
        if state not in {"healthy", "degraded", "critical"}:
            state = "unknown"
        if timestamp and end_us - timestamp > 30_000_000:
            state = "stale"
        kind = s if s in {"database", "gateway", "cache"} else "service"
        nodes.append(Node(service=s, kind=kind, state=state, observed_us=timestamp or None))
    return Graph(
        nodes=nodes, edges=[pairs[k] for k in sorted(pairs)], start_us=start_us, end_us=end_us
    )


def reverse_paths(edges: list[Edge], origin: str, depth: int = 8) -> dict[str, list[str]]:
    callers: dict[str, list[str]] = {}
    for e in edges:
        callers.setdefault(e.dependency, []).append(e.caller)
    paths = {origin: [origin]}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        if len(paths[node]) - 1 >= depth:
            continue
        for caller in sorted(callers.get(node, [])):
            if caller not in paths:
                paths[caller] = [*paths[node], caller]
                queue.append(caller)
    del paths[origin]
    return paths
