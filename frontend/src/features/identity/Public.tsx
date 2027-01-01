import { useEffect, useState } from "react";
import { Link, useNavigate, useLocation } from "react-router";
import { Info, ArrowUpRight } from "lucide-react";
import { hosted } from "../../services/probes";
import {
  AccessError,
  account,
  enterDemo,
  exchange,
  passwordIssue,
  privateEntry,
  provider,
  recovering,
  returnPath,
  signOut,
} from "../../services/identity";
import {
  CallbackIssue,
  callbackMessages,
  completeCallback,
} from "../../services/callback";
import { Field, Form, FormIssue, passwordUpdateIssue, value } from "./forms";

const passwordHelp = "Use at least 12 characters and at most 72 UTF-8 bytes.";
export function NewPassword() {
  return (
    <>
      <Field
        name="password"
        label="New password"
        type="password"
        auto="new-password"
        min={12}
        max={72}
        hint={passwordHelp}
      />
      <Field
        name="confirm"
        label="Confirm new password"
        type="password"
        auto="new-password"
        min={12}
        max={72}
      />
    </>
  );
}
export function requirePassword(data: FormData) {
  const password = value(data, "password"),
    issue = passwordIssue(password, value(data, "confirm"));
  if (issue) throw new FormIssue(issue);
  return password;
}
export function Public({ page }: { page: string }) {
  const navigate = useNavigate(),
    location = useLocation();
  const [setup, setSetup] = useState<
    "checking" | "ready" | "missing" | "error"
  >("checking");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    if (page === "callback") {
      void completeCallback(exchange).then(
        (path) => {
          if (active)
            navigate(path, {
              replace: true,
              state: { emailConfirmed: path === "/auth/workspace" },
            });
        },
        (error: unknown) => {
          if (active)
            navigate("/auth/error", {
              replace: true,
              state: {
                reason:
                  error instanceof CallbackIssue ? error.reason : "unavailable",
              },
            });
        },
      );
    } else {
      void provider().then(
        (p) => {
          if (active) setSetup(p ? "ready" : "missing");
        },
        () => {
          if (active) setSetup("error");
        },
      );
    }
    return () => {
      active = false;
    };
  }, [page, navigate, attempt]);
  if (page === "callback")
    return <p role="status">Checking your one-time link…</p>;
  if (["expired", "denied", "error", "signed-out"].includes(page))
    return (
      <>
        {page === "error" && (
          <p className="id-note" role="status">
            {
              callbackMessages[
                Object.hasOwn(callbackMessages, location.state?.reason)
                  ? (location.state.reason as keyof typeof callbackMessages)
                  : "invalid"
              ]
            }
          </p>
        )}
        {page === "signed-out" && location.state?.passwordUpdated && (
          <p role="status">Password updated. Sign in with your new password.</p>
        )}
        {location.state?.revocationPending && (
          <p className="id-alert" role="status">
            This tab is signed out. A service was unavailable during revocation.
            Existing access may last until expiry.
          </p>
        )}
        <Link className="id-link" to="/auth/login">
          Return to sign in <ArrowUpRight size={16} />
        </Link>
        {page === "error" && (
          <Link className="id-link" to="/auth/forgot-password">
            Request another recovery link
          </Link>
        )}
      </>
    );
  if (page === "verify")
    return (
      <>
        <p className="id-note">
          If your address is eligible, check your inbox and spam folder. Open
          the newest link within 15 minutes in the same browser profile. A new
          tab is fine.
        </p>
        <Link className="id-link" to="/auth/login">
          Return to sign in
        </Link>
      </>
    );
  if (page === "reset-password" && !recovering())
    return (
      <>
        <p className="id-note">
          Open a fresh recovery link in the browser profile where you requested
          it.
        </p>
        <Link className="id-link" to="/auth/forgot-password">
          Request a recovery link
        </Link>
      </>
    );
  const login = page === "login",
    signup = page === "signup",
    forgot = page === "forgot-password";
  const button = login
    ? "Sign in"
    : signup
      ? "Create account"
      : forgot
        ? "Send recovery link"
        : "Save new password";
  async function submit(data: FormData) {
    const auth = await provider();
    if (!auth) throw new AccessError(503);
    const email = value(data, "email").trim(),
      redirectTo = window.location.origin + "/auth/callback";
    if (login) {
      const { error } = await auth.signInWithPassword({
        email,
        password: value(data, "password"),
      });
      if (error) {
        if (error.status === 429) throw new AccessError(429);
        throw new FormIssue(
          "Sign-in failed. Check your details and try again.",
        );
      }
      privateEntry();
      try {
        await account("/auth/session");
      } catch (issue) {
        if (issue instanceof AccessError && issue.status === 503)
          throw new FormIssue(
            hosted
              ? "The hosted API could not open your workspace session (HTTP 503). Wait a minute and try again."
              : "The local API could not open your workspace session (HTTP 503). Check that the API can reach Supabase, then try again.",
          );
        throw issue;
      }
      navigate(returnPath(new URLSearchParams(location.search).get("next")), {
        replace: true,
      });
    } else if (signup || forgot) {
      const result = signup
        ? await auth.signUp({
            email,
            password: requirePassword(data),
            options: {
              emailRedirectTo: redirectTo,
              data: { full_name: value(data, "name").trim() },
            },
          })
        : await auth.resetPasswordForEmail(email, { redirectTo });
      if (
        result.error &&
        (result.error.status === 429 ||
          !result.error.status ||
          result.error.status >= 500)
      )
        throw new AccessError(result.error.status || 503);
      if (result.error?.code === "weak_password")
        throw new FormIssue("Choose a longer or less predictable passphrase.");
      if (
        result.error?.code === "email_provider_disabled" ||
        result.error?.code === "signup_disabled"
      )
        throw new FormIssue(
          "Email registration is unavailable for this installation.",
        );
      if (
        signup &&
        result.data &&
        "session" in result.data &&
        result.data.session
      ) {
        await signOut();
        throw new FormIssue(
          "Email confirmation must be enabled for this project.",
        );
      }
      navigate("/auth/verify", { replace: true });
    } else {
      if (!recovering()) throw new FormIssue("Request a new recovery link.");
      const { error } = await auth.updateUser({
        password: requirePassword(data),
      });
      if (error)
        throw passwordUpdateIssue(
          error.code,
          "The password could not be updated. Request a fresh link or choose another password.",
        );
      const revoked = await signOut();
      navigate("/auth/signed-out", {
        replace: true,
        state: { revocationPending: !revoked, passwordUpdated: true },
      });
    }
  }
  return (
    <>
      {hosted && setup === "checking" && (
        <p className="id-note" role="status">
          Connecting to the demo. After an idle period, startup may take a
          minute or more.
        </p>
      )}
      {setup === "missing" && (
        <div className="id-note">
          <Info size={17} />
          <p>
            <strong>Private access needs setup</strong>
            <br />
            Connect Supabase Auth to enable email sign-in on this installation.
          </p>
        </div>
      )}
      {setup === "error" && (
        <p className="id-alert" role="alert">
          {hosted
            ? "The service may still be starting. Wait a minute, then try again."
            : "Account configuration is unavailable."}{" "}
          <button className="id-inline" onClick={() => retry(attempt + 1)}>
            Try again
          </button>
        </p>
      )}
      <Form label={button} run={submit} disabled={setup !== "ready"}>
        {signup && <Field name="name" label="Full name" auto="name" />}
        {(login || signup || forgot) && (
          <Field
            name="email"
            label="Email address"
            type="email"
            auto="email"
            max={254}
          />
        )}
        {login && (
          <>
            <Field
              name="password"
              label="Password"
              type="password"
              auto="current-password"
              max={1024}
            />
            <Link className="id-forgot" to="/auth/forgot-password">
              Forgot password?
            </Link>
          </>
        )}
        {(signup || page === "reset-password") && <NewPassword />}
      </Form>
      <p className="id-switch">
        {login ? (
          <>
            New to SentinelAI? <Link to="/auth/signup">Create an account</Link>
          </>
        ) : (
          <Link to="/auth/login">Back to sign in</Link>
        )}
      </p>
      {login && (
        <div className="id-demo">
          <h2>Demo workspace</h2>
          <p>
            Explore an isolated workspace for 30 minutes without an account.
            {hosted && " Use simulated data only."}
          </p>
          <Form
            label="Enter demo workspace"
            run={async () => {
              await enterDemo();
              navigate("/auth/workspace", { replace: true });
            }}
          />
        </div>
      )}
    </>
  );
}
