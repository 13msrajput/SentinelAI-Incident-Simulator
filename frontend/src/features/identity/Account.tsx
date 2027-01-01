import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import {
  account,
  AccessError,
  provider,
  signOut,
  type Session,
  type Workspace,
  type Member,
  type AuditEvent,
} from "../../services/identity";
import { Field, Form, message, passwordUpdateIssue, value } from "./forms";
import { NewPassword, requirePassword } from "./Public";

function Team({ workspace }: { workspace: Workspace }) {
  const path = "/workspaces/" + workspace.id;
  const [data, setData] = useState<{
    members: Member[];
    events: AuditEvent[];
  } | null>(null);
  const [error, setError] = useState(""),
    [code, setCode] = useState(""),
    [version, refresh] = useState(0);
  const admin = ["owner", "administrator"].includes(workspace.role);
  useEffect(() => {
    let live = true;
    void Promise.all([
      account<Member[]>(path + "/members"),
      admin
        ? account<AuditEvent[]>(path + "/audit-events")
        : Promise.resolve([]),
    ]).then(
      ([members, events]) => {
        if (live) {
          setData({ members, events });
          setError("");
        }
      },
      (err) => {
        if (live) {
          setData(null);
          setError(message(err));
        }
      },
    );
    return () => {
      live = false;
    };
  }, [path, version, admin]);
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button className="id-inline" onClick={() => refresh(version + 1)}>
          Retry
        </button>
      </p>
    );
  if (!data) return <p role="status">Reading membership…</p>;
  const allowed =
    workspace.role === "owner"
      ? ["viewer", "engineer", "administrator", "owner"]
      : ["viewer", "engineer"];
  return (
    <section className="id-section">
      <h2>Members</h2>
      <ul className="id-list">
        {data.members.map((member) => (
          <li key={member.id}>
            <span>{member.display_name || "Workspace member"}</span>
            <small>{member.role}</small>
            {admin && allowed.includes(member.role) && (
              <details>
                <summary>Manage membership</summary>
                <Form
                  label="Apply change"
                  run={async (d) => {
                    const role = value(d, "role");
                    await account(
                      path + "/members/" + member.id,
                      role === "remove" ? "DELETE" : "PATCH",
                      role === "remove" ? undefined : { role },
                    );
                    setCode("");
                    refresh(version + 1);
                    return "Membership updated.";
                  }}
                >
                  <label>
                    Membership role
                    <select defaultValue={member.role} name="role">
                      {allowed.map((r) => (
                        <option key={r}>{r}</option>
                      ))}
                      <option value="remove">Remove member</option>
                    </select>
                  </label>
                  <label>
                    <input type="checkbox" required /> Confirm this change
                  </label>
                </Form>
              </details>
            )}
          </li>
        ))}
      </ul>
      {admin && (
        <>
          <details>
            <summary>Invite a member</summary>
            <Form
              label="Create invitation"
              run={async (d) => {
                const result = await account<{ code: string }>(
                  path + "/members",
                  "POST",
                  { role: value(d, "inviteRole") },
                );
                setCode(result.code);
                refresh(version + 1);
              }}
            >
              <label>
                Invitation role
                <select name="inviteRole">
                  {allowed
                    .filter((r) => r !== "owner")
                    .map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                </select>
              </label>
            </Form>
            {code && (
              <p role="status">
                Share this single-use code privately. It expires in 30 minutes.{" "}
                <code>{code}</code>
              </p>
            )}
          </details>
          <details>
            <summary>Security audit</summary>
            <ul className="id-list">
              {data.events.map((e) => (
                <li key={e.id}>
                  <span>{e.action}</span>
                  <time>{new Date(e.occurred_at * 1000).toLocaleString()}</time>
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </section>
  );
}
function Onboarding() {
  const navigate = useNavigate();
  const [requestKey] = useState(() => crypto.randomUUID());
  return (
    <>
      <Form
        label="Create workspace"
        run={async (d) => {
          const w = await account<Workspace>("/workspaces", "POST", {
            name: value(d, "workspace"),
            request_key: requestKey,
          });
          navigate("/auth/workspace?w=" + encodeURIComponent(w.id), {
            replace: true,
          });
        }}
      >
        <Field name="workspace" label="Workspace name" auto="organization" />
      </Form>
      <details className="id-section">
        <summary>Have an invitation?</summary>
        <Form
          label="Join workspace"
          run={async (d) => {
            const w = await account<Workspace>("/invitations/accept", "POST", {
              code: value(d, "invite").trim(),
            });
            navigate("/auth/workspace?w=" + encodeURIComponent(w.id), {
              replace: true,
            });
          }}
        >
          <Field name="invite" label="Invitation code" auto="off" max={43} />
        </Form>
      </details>
    </>
  );
}
export function Account({ page }: { page: string }) {
  const navigate = useNavigate(),
    emailConfirmed = useLocation().state?.emailConfirmed === true,
    [params, setParams] = useSearchParams();
  const [session, setSession] = useState<Session | null>(null),
    [error, setError] = useState(""),
    [version, refresh] = useState(0);
  useEffect(() => {
    let active = true,
      sequence = 0,
      timer: ReturnType<typeof setTimeout>;
    function expired() {
      if (active) navigate("/auth/expired", { replace: true });
    }
    async function read() {
      const seq = ++sequence;
      try {
        const s = await account<Session>("/auth/session");
        if (!active || seq !== sequence) return;
        if (s.kind === "demo" && page !== "workspace") {
          navigate("/auth/denied", { replace: true });
          return;
        }
        if (!s.workspaces.length && page === "workspace") {
          navigate("/auth/onboarding", {
            replace: true,
            state: { emailConfirmed },
          });
          return;
        }
        setSession(s);
        setError("");
        clearTimeout(timer);
        timer = setTimeout(
          () => void read(),
          Math.max(100, s.expires_at * 1000 - Date.now() + 50),
        );
      } catch (err) {
        if (!active || seq !== sequence) return;
        setSession(null);
        if (err instanceof AccessError && err.status === 401) {
          expired();
          return;
        }
        if (err instanceof AccessError && err.status === 403) {
          navigate("/auth/denied", { replace: true });
          return;
        }
        setError(message(err));
      }
    }
    function visible() {
      if (document.visibilityState === "visible") void read();
    }
    void read();
    window.addEventListener("sentinel-session-ended", expired);
    window.addEventListener("sentinel-session-refreshed", visible);
    document.addEventListener("visibilitychange", visible);
    return () => {
      active = false;
      clearTimeout(timer);
      window.removeEventListener("sentinel-session-ended", expired);
      window.removeEventListener("sentinel-session-refreshed", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [page, navigate, version, emailConfirmed]);
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button className="id-inline" onClick={() => refresh(version + 1)}>
          Retry
        </button>
      </p>
    );
  if (!session) return <p role="status">Checking session…</p>;
  const selected = params.get("w"),
    workspace = selected
      ? session.workspaces.find((w) => w.id === selected)
      : session.workspaces[0];
  const privateUser = session.kind === "private";
  async function logout() {
    const revoked = await signOut();
    navigate("/auth/signed-out", {
      replace: true,
      state: { revocationPending: !revoked },
    });
  }
  return (
    <>
      {privateUser && emailConfirmed && <p role="status">Email confirmed.</p>}
      {privateUser && (
        <nav className="id-tabs" aria-label="Account settings">
          {["workspace", "profile", "security"].map((p) => (
            <Link
              key={p}
              aria-current={p === page ? "page" : undefined}
              to={"/auth/" + p + (workspace ? "?w=" + workspace.id : "")}
            >
              {p}
            </Link>
          ))}
        </nav>
      )}
      {page === "onboarding" && <Onboarding />}
      {page === "profile" && session.profile && (
        <Form
          label="Save profile"
          run={async (d) => {
            await account("/me", "PATCH", { display_name: value(d, "name") });
            return "Profile saved.";
          }}
        >
          <Field
            name="name"
            label="Display name"
            auto="name"
            defaultValue={session.profile.display_name}
          />
        </Form>
      )}
      {page === "security" && (
        <>
          <h2>Change password</h2>
          <Form
            label="Update password"
            run={async (d) => {
              const auth = await provider();
              if (!auth) throw new AccessError(503);
              const { error } = await auth.updateUser({
                current_password: value(d, "current"),
                password: requirePassword(d),
              });
              if (error)
                throw passwordUpdateIssue(
                  error.code,
                  "Password update failed. Check your current password or request recovery.",
                );
              await logout();
            }}
          >
            <Field
              name="current"
              label="Current password"
              type="password"
              auto="current-password"
              max={1024}
            />
            <NewPassword />
          </Form>
        </>
      )}
      {page === "workspace" && (
        <>
          {privateUser && (
            <>
              <label className="id-field">
                Current workspace
                <select
                  value={workspace?.id ?? ""}
                  onChange={(e) => setParams({ w: e.target.value })}
                >
                  {!workspace && <option value="">Choose a workspace</option>}
                  {session.workspaces.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </select>
              </label>
              <Link className="id-link" to="/auth/onboarding">
                Create or join a workspace
              </Link>
            </>
          )}
          {workspace ? (
            <>
              <h2>{workspace.name}</h2>
              <p className="role-note">
                {
                  {
                    demo: "Isolated simulator · No private resources",
                    owner:
                      "Manage members, model releases and simulator approvals.",
                    administrator:
                      "Manage operators and review simulator actions.",
                    engineer:
                      "Investigate incidents and submit proposed actions.",
                    viewer: "Read-only access to workspace evidence.",
                  }[workspace.role]
                }
              </p>
              <Link className="id-link" to={"/monitor?w=" + workspace.id}>
                Open operational overview
              </Link>
              <dl className="id-facts">
                <dt>Access role</dt>
                <dd>{workspace.role}</dd>
                <dt>{privateUser ? "Access token expires" : "Session ends"}</dt>
                <dd>
                  {new Date(session.expires_at * 1000).toLocaleTimeString()}
                </dd>
              </dl>
              {["owner", "administrator"].includes(workspace.role) && (
                <details key={workspace.id}>
                  <summary>Rename workspace</summary>
                  <Form
                    label="Save workspace name"
                    run={async (data) => {
                      await account<Workspace>(
                        "/workspaces/" + workspace.id,
                        "PATCH",
                        { name: value(data, "newName") },
                      );
                      refresh((v) => v + 1);
                      return "Workspace renamed.";
                    }}
                  >
                    <Field
                      name="newName"
                      label="New workspace name"
                      auto="off"
                      defaultValue={workspace.name}
                    />
                  </Form>
                </details>
              )}
              {workspace.role !== "demo" && (
                <Team
                  key={workspace.id + workspace.role}
                  workspace={workspace}
                />
              )}
            </>
          ) : (
            <p role="alert">Workspace access is unavailable.</p>
          )}
        </>
      )}
      <div className="id-signout">
        <Form label="Sign out" run={logout} />
      </div>
    </>
  );
}
