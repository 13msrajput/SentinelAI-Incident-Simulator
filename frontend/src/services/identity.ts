import type { GoTrueClient } from "@supabase/auth-js";
import { CallbackIssue } from "./callback";
import { rateLimited } from "./admission";
import { base } from "./probes";

export type Role = "owner" | "administrator" | "engineer" | "viewer" | "demo";
export type Workspace = { id: string; name: string; role: Role };
export type Profile = { id: string; display_name: string };
export type Session = {
  kind: "private" | "demo";
  expires_at: number;
  profile: Profile | null;
  workspaces: Workspace[];
};
export type Member = Profile & { role: Role };
export type AuditEvent = {
  id: string;
  occurred_at: number;
  action: string;
  actor_id: string | null;
};
type Config = { issuer: string | null; publishable_key: string | null };
let sdk: GoTrueClient | null = null;
let initializing: Promise<GoTrueClient | null> | null = null;
let guest: { token: string; expires_at: number } | null = null;
let recovery = false;
let ending = false;
export class AccessError extends Error {
  constructor(
    readonly status: number,
    readonly requestId?: string,
    readonly reason?: string,
  ) {
    super("Account request failed");
  }
}
export function returnPath(value: string | null) {
  return value &&
    [
      "/auth/workspace",
      "/auth/profile",
      "/auth/security",
      "/auth/onboarding",
    ].includes(value)
    ? value
    : "/auth/workspace";
}
export function sessionStorageAdapter(storageKey: string, issuer: string) {
  const memory = new Map<string, string>();
  const sharedKey = "sentinel-pkce:" + issuer;
  const lifetime = 15 * 60_000;
  let observed: string | null = null;
  // Share only the SDK's single-flow verifier. Its session and broadcast key stay document-local.
  const isVerifier = (key: string) => key === storageKey + "-code-verifier";
  function discard(record: string | null) {
    if (record && localStorage.getItem(sharedKey) === record)
      localStorage.removeItem(sharedKey);
  }
  function read(record: string | null) {
    if (!record) return null;
    try {
      const { value, until } = JSON.parse(record);
      if (
        typeof value === "string" &&
        Number.isFinite(until) &&
        until > Date.now() &&
        until <= Date.now() + lifetime
      )
        return value as string;
    } catch {
      /* Discard malformed transaction data. */
    }
    return null;
  }
  function pruneExpired() {
    try {
      const record = localStorage.getItem(sharedKey);
      if (!read(record)) discard(record);
    } catch {
      /* Ordinary password sign-in can still use memory if storage is disabled. */
    }
  }
  pruneExpired();
  return {
    getItem(key: string) {
      if (!isVerifier(key)) return memory.get(key) ?? null;
      observed = localStorage.getItem(sharedKey);
      if (observed) {
        const value = read(observed);
        if (!value) discard(observed);
        return value;
      }
      // Honor a still-live, same-tab transaction from the previous native build.
      const legacy = read(sessionStorage.getItem("sentinel-pkce"));
      if (!legacy) sessionStorage.removeItem("sentinel-pkce");
      return legacy;
    },
    setItem(key: string, value: string) {
      if (!isVerifier(key)) {
        memory.set(key, value);
        return;
      }
      sessionStorage.removeItem("sentinel-pkce");
      const record = JSON.stringify({ value, until: Date.now() + lifetime });
      localStorage.setItem(sharedKey, record);
      observed = record;
      window.setTimeout(pruneExpired, lifetime);
    },
    removeItem(key: string) {
      if (!isVerifier(key)) {
        memory.delete(key);
        return;
      }
      discard(observed);
      observed = null;
      sessionStorage.removeItem("sentinel-pkce");
    },
  };
}
async function request<T>(
  path: string,
  method: string,
  body?: unknown,
  token?: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(base + path, {
    method,
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    referrerPolicy: "no-referrer",
    signal: signal
      ? AbortSignal.any([signal, AbortSignal.timeout(10000)])
      : AbortSignal.timeout(path.endsWith("/finish") ? 60000 : 10000),
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const id = response.headers.get("X-Request-ID");
    const reason = response.headers.get("X-Incident-Reason") ?? undefined;
    if (
      response.status === 429 &&
      reason === "request_rate" &&
      path.startsWith("/workspaces/") &&
      !/\/telemetry\/(batches|imports|span-adapter)$/.test(path)
    )
      rateLimited(response.headers.get("Retry-After"));
    throw new AccessError(
      response.status,
      id?.match(/^[a-f0-9]{8}(?=-)/i)?.[0],
      reason,
    );
  }
  return response.status === 204
    ? (undefined as T)
    : ((await response.json()) as T);
}
export async function provider(): Promise<GoTrueClient | null> {
  if (initializing) return initializing;
  initializing = (async () => {
    const config = await request<Config>("/auth/config", "GET");
    if (!config.issuer || !config.publishable_key) return null;
    const { GoTrueClient } = await import("@supabase/auth-js");
    // Unique channel per document prevents SDK broadcasts from sharing in-memory sessions across tabs.
    const storageKey = "sentinel-" + crypto.randomUUID();
    sdk = new GoTrueClient({
      url: config.issuer,
      headers: { apikey: config.publishable_key },
      storageKey,
      storage: sessionStorageAdapter(storageKey, config.issuer),
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: false,
      flowType: "pkce",
      debug: false,
      fetch: (input, init) =>
        fetch(input, {
          ...init,
          credentials: "omit",
          referrerPolicy: "no-referrer",
          redirect: "error",
          signal: AbortSignal.any([
            AbortSignal.timeout(10000),
            ...(init?.signal ? [init.signal] : []),
          ]),
        }),
    });
    sdk.onAuthStateChange((event) => {
      if (event === "SIGNED_OUT") recovery = false;
      if (event === "SIGNED_OUT" && !ending)
        window.dispatchEvent(new Event("sentinel-session-ended"));
      if (event === "TOKEN_REFRESHED")
        window.dispatchEvent(new Event("sentinel-session-refreshed"));
    });
    return sdk;
  })().catch((error: unknown) => {
    initializing = null;
    throw error;
  });
  return initializing;
}
async function bearer() {
  if (guest) {
    if (guest.expires_at * 1000 <= Date.now()) {
      guest = null;
      throw new AccessError(401);
    }
    return guest.token;
  }
  const auth = await provider();
  const result = await auth?.getSession();
  if (
    result?.error &&
    (!result.error.status ||
      result.error.status >= 500 ||
      result.error.status === 429)
  )
    throw new AccessError(503);
  const session = result?.data.session;
  if (!session) throw new AccessError(401);
  return session.access_token;
}
export async function account<T>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
) {
  try {
    return await request<T>(path, method, body, await bearer(), signal);
  } catch (error) {
    if (error instanceof AccessError && error.status === 401 && !ending) {
      guest = null;
      recovery = false;
      const previous = sdk;
      sdk = null;
      initializing = null;
      if (previous) await previous.dispose();
      window.dispatchEvent(new Event("sentinel-session-ended"));
    }
    throw error;
  }
}
export async function enterDemo() {
  if (sdk && (await sdk.getSession()).data.session) await signOut();
  guest = await request<{ token: string; expires_at: number }>(
    "/demo-sessions",
    "POST",
  );
}
export async function signOut() {
  ending = true;
  let failed = false;
  try {
    try {
      await account("/auth/logout", "POST");
    } catch {
      failed = true;
    }
    if (sdk && !guest) {
      try {
        if ((await sdk.signOut({ scope: "local" })).error) failed = true;
      } catch {
        failed = true;
      }
    }
  } finally {
    guest = null;
    recovery = false;
    const previous = sdk;
    sdk = null;
    initializing = null;
    if (previous) await previous.dispose();
    ending = false;
  }
  return !failed;
}
export async function exchange(code: string) {
  recovery = false;
  const auth = await provider();
  if (!auth) throw new CallbackIssue("unavailable");
  const result = await auth.exchangeCodeForSession(code);
  if (result.error) {
    const { code, status } = result.error;
    if (code === "pkce_code_verifier_not_found")
      throw new CallbackIssue("verifier");
    if (
      code === "flow_state_expired" ||
      code === "flow_state_not_found" ||
      code === "otp_expired"
    )
      throw new CallbackIssue("expired");
    throw new CallbackIssue(
      !status || status >= 500 || status === 429 ? "unavailable" : "invalid",
    );
  }
  if (!result.data.session) throw new CallbackIssue("invalid");
  guest = null;
  recovery =
    "redirectType" in result.data && result.data.redirectType === "recovery";
  return recovery ? "/auth/reset-password" : "/auth/workspace";
}
export function recovering() {
  return recovery;
}
export function privateEntry() {
  guest = null;
  recovery = false;
}
export function passwordIssue(password: string, confirm: string) {
  if (password.length < 12 || new TextEncoder().encode(password).length > 72)
    return "Use at least 12 characters and at most 72 UTF-8 bytes.";
  return password === confirm ? "" : "The passwords must match.";
}
