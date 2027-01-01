export const hosted = import.meta.env.VITE_API_BASE?.startsWith("https://");
export const probes = [
  {
    key: "health",
    name: "API liveness",
    target: "FastAPI",
    description: "Confirms that the API process can respond to a request.",
  },
  {
    key: "ready",
    name: "Database readiness",
    target: hosted ? "PostgreSQL" : "SQLite",
    description:
      "Confirms that the API can read the expected database schema revision.",
  },
] as const;
export type Probe = (typeof probes)[number];
export type ProbeResult = {
  key: Probe["key"];
  state: "passed" | "failed" | "unavailable";
  status: number | null;
  duration: number;
  id: string | null;
  time: number;
};
export type Run = { time: number; results: ProbeResult[] };
export const base = (import.meta.env.VITE_API_BASE || "/api/v1").replace(
  /\/$/,
  "",
);
const uuid = /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i;

async function readProbe(
  probe: Probe,
  signal: AbortSignal,
): Promise<ProbeResult> {
  const start = performance.now();
  const result: ProbeResult = {
    key: probe.key,
    state: "unavailable",
    status: null,
    duration: 0,
    id: null,
    time: Date.now(),
  };
  try {
    const response = await fetch(base + "/" + probe.key, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
      cache: "no-store",
      credentials: "omit",
    });
    result.status = response.status;
    const body: unknown = await response.json();
    const id = response.headers.get("X-Request-ID");
    if (
      body &&
      typeof body === "object" &&
      "request_id" in body &&
      id &&
      uuid.test(id) &&
      id === body.request_id
    ) {
      result.id = id;
      if (response.status === 200 && "status" in body && body.status === "ok")
        result.state = "passed";
      else if (
        response.status === 503 &&
        "status" in body &&
        body.status === 503
      )
        result.state = "failed";
    }
  } catch (error) {
    if (signal.aborted) throw error;
  }
  result.duration = Math.round(performance.now() - start);
  result.time = Date.now();
  return result;
}
export async function checkSystem(signal: AbortSignal): Promise<Run> {
  const results = await Promise.all(
    probes.map((probe) => readProbe(probe, signal)),
  );
  return { time: Date.now(), results };
}
export function verdict(run: Run | undefined) {
  if (!run) return "Checking system";
  if (run.results.every((r) => r.state === "passed"))
    return "All checks passed";
  if (run.results.every((r) => r.state === "unavailable"))
    return "Connection unavailable";
  return "Attention required";
}
export const clock = (time: number) =>
  new Date(time).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
