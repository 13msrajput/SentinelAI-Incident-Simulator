export const callbackMessages = {
  invalid: "This link is incomplete or invalid. Use the original email link.",
  expired:
    "This link has expired or has already been used. Start a fresh request.",
  verifier:
    "No pending request was found in this browser profile. The link may already have been used. Start a fresh request here and open the newest email in this profile.",
  unavailable:
    "The authentication service could not complete the exchange. Check the connection before starting a fresh request.",
};
export class CallbackIssue extends Error {
  constructor(readonly reason: keyof typeof callbackMessages) {
    super(callbackMessages[reason]);
  }
}

function capture(url: URL): string | CallbackIssue {
  const fragment = new URLSearchParams(url.hash.slice(1));
  const error =
    url.searchParams.get("error_code") ?? fragment.get("error_code");
  if (error === "otp_expired" || error === "flow_state_expired")
    return new CallbackIssue("expired");
  const code = url.searchParams.get("code");
  if (
    url.hash ||
    url.searchParams.size !== 1 ||
    !code ||
    !/^[a-zA-Z0-9._~-]{1,512}$/.test(code)
  )
    return new CallbackIssue("invalid");
  return code;
}

let pending: string | CallbackIssue | null = null;
if (window.location.pathname === "/auth/callback") {
  pending = capture(new URL(window.location.href));
  window.history.replaceState(null, "", "/auth/callback");
}

let exchanging: Promise<string> | null = null;
export function completeCallback(exchange: (code: string) => Promise<string>) {
  if (exchanging) return exchanging;
  const captured = pending;
  pending = null;
  // Remounted effects observe the same exchange. A later visit needs a new link.
  exchanging = Promise.resolve()
    .then(() => {
      if (typeof captured !== "string")
        throw captured ?? new CallbackIssue("invalid");
      return exchange(captured);
    })
    .finally(() => {
      exchanging = null;
    });
  return exchanging;
}
