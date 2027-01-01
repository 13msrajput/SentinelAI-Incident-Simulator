import { useSearchParams } from "react-router";
import {
  BrainCircuit,
  ShieldCheck,
  History as Timeline,
  ClipboardList,
} from "lucide-react";
import { lazy, Suspense, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { account, AccessError, type Member } from "../../services/identity";
import { Resolution } from "./Resolution";
import {
  type Detail,
  type Evidence,
  type History,
  type Entry,
  issue,
  stamp,
  label,
  levels,
  useIncidentRead,
} from "./data";
import { EvidencePanel } from "./Evidence";
import { Investigator } from "../knowledge/Reader";

const Review = lazy(async () => ({
  default: (await import("../remediation/Review")).Review,
}));

export function IncidentDetail({
  base,
  id,
  wid,
  canWrite,
  local = false,
  members,
  name,
  back,
}: {
  base: string;
  id: string;
  env: string;
  wid: string;
  canWrite: boolean;
  local?: boolean;
  members: Member[];
  name: (s: string | null) => string;
  back: () => void;
}) {
  const item = useIncidentRead<Detail>(base, "/" + id);
  const [after, setAfter] = useState(0);
  const [params, setParams] = useSearchParams();
  const desk = params.get("desk");
  function switchDesk(key: string) {
    const next = new URLSearchParams(params);
    next.delete("job");
    if (key) next.set("desk", key);
    else next.delete("desk");
    setParams(next);
    requestAnimationFrame(() => {
      const bar = document.getElementById("incident-tools");
      bar?.scrollIntoView({ block: "nearest" });
      bar?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus();
    });
  }
  const events = useIncidentRead<History>(
    base,
    "/" + id + "/timeline?after=" + after,
  );
  const cache = useQueryClient();
  const submitting = useRef(false);
  const refresh = () => {
    change.reset();
    void cache.invalidateQueries({ queryKey: ["incidents", base] });
  };
  const change = useMutation({
    networkMode: "always",
    onSettled: () => {
      submitting.current = false;
    },
    mutationFn: (body: Record<string, unknown>) =>
      account<Detail>(base + "/" + id + "/commands", "POST", {
        revision: item.data?.incident.revision,
        change: body,
      }),
    onSuccess: async (result) => {
      void cache.invalidateQueries({
        queryKey: ["workspace-tools", base, "/activity"],
      });
      cache.setQueryData(["incidents", base, "/" + id], result);
      await events.refetch();
    },
    onError: () =>
      void cache.invalidateQueries({
        queryKey: ["incidents", base, "/" + id + "/resolution"],
      }),
  });
  const download = useMutation({
    mutationFn: () => account<object>(base + "/" + id + "/report"),
    onSuccess: (report) => {
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(report, null, 2)], {
          type: "application/json",
        }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = item.data?.incident.reference + ".json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  if (item.isPending) return <p role="status">Loading incident record…</p>;
  if (item.isError)
    return (
      <p role="alert">
        {issue(item.error)}{" "}
        <button onClick={() => void item.refetch()}>Retry</button>{" "}
        <button onClick={back}>Back to queue</button>
      </p>
    );
  const d = item.data,
    i = d.incident,
    evidence = d.latest_snapshot;
  return (
    <section className="inc-work incident-detail">
      <div className="inc-links">
        <button onClick={back}>Back to queue</button>
        {canWrite && (
          <button
            onClick={() => download.mutate()}
            disabled={download.isPending}
          >
            Export JSON report
          </button>
        )}
        {download.isError && <p role="alert">{issue(download.error)}</p>}
      </div>
      <div className="inc-head">
        <div>
          <code>
            {i.reference} · Revision {i.revision}
          </code>
          <h1>{i.title}</h1>
          <p>{i.description}</p>
        </div>
        <strong className={"level-" + i.severity}>
          {label(i.severity)} · {label(i.status)}
        </strong>
      </div>
      <dl className="inc-facts">
        <div>
          <dt>Assigned to</dt>
          <dd>{name(i.owner)}</dd>
        </div>
        <div>
          <dt>Created · operator clock</dt>
          <dd>{stamp(i.created)}</dd>
        </div>
        <div>
          <dt>Detected · observation clock</dt>
          <dd>{stamp(i.detected)}</dd>
        </div>
        <div>
          <dt>Implicated services</dt>
          <dd>{i.services.join(", ")}</dd>
        </div>
        {i.tags.length > 0 && (
          <div>
            <dt>Tags</dt>
            <dd>{i.tags.join(", ")}</dd>
          </div>
        )}
      </dl>
      <nav id="incident-tools" aria-label="Incident workspace">
        <button
          aria-pressed={!desk || (desk === "remediate" && !i.run_id)}
          onClick={() => switchDesk("")}
        >
          <ClipboardList />
          Response
        </button>
        <button
          aria-pressed={desk === "investigate"}
          onClick={() => switchDesk("investigate")}
        >
          <BrainCircuit />
          AI investigator
        </button>
        {i.run_id && (
          <button
            aria-pressed={desk === "remediate"}
            onClick={() => switchDesk("remediate")}
          >
            <ShieldCheck />
            Remediation
          </button>
        )}
        <button
          aria-pressed={desk === "timeline"}
          onClick={() => switchDesk("timeline")}
        >
          <Timeline />
          Timeline
        </button>
      </nav>
      {desk === "investigate" && (
        <>
          {i.run_id && (
            <div className="inc-links">
              <button onClick={() => switchDesk("remediate")}>
                Review simulator remediation
              </button>
            </div>
          )}
          <Investigator
            key={params.get("job")}
            initialJob={params.get("job")}
            base={base + "/" + id + "/investigations"}
            revision={i.revision}
            snapshot={d.snapshot_revision}
            canWrite={canWrite}
            local={local}
          />
        </>
      )}
      {desk === "remediate" && i.run_id && i.environment_id === "commerce" && (
        <Suspense
          fallback={
            <p className="skeleton" role="status">
              Loading remediation…
            </p>
          }
        >
          <Review base={base} incident={i} wid={wid} canWrite={canWrite} />
        </Suspense>
      )}
      {desk === "remediate" && !i.run_id && (
        <p role="status">
          Only a correlated simulator incident supports remediation.
        </p>
      )}
      <div
        className="inc-columns"
        data-desk={desk === "remediate" && !i.run_id ? "" : desk}
      >
        <div className="inc-work">
          {evidence && i.run_id && d.snapshot_revision ? (
            <EvidencePanel
              evidence={evidence}
              revision={d.snapshot_revision}
              wid={wid}
              run={i.run_id}
            />
          ) : (
            <section className="panel inc-panel">
              <h3>Investigation evidence</h3>
              <p>Operator-created incident. No correlated alert is attached.</p>
            </section>
          )}
          <section className="panel inc-panel">
            <h3>Operator assessment</h3>
            {d.assessment ? (
              <EventFacts
                entry={d.assessment}
                wid={wid}
                run={i.run_id}
                name={name}
              />
            ) : (
              <p>Root cause is unconfirmed.</p>
            )}
          </section>
          {d.postmortem && (
            <section className="panel inc-panel">
              <h3>Postmortem</h3>
              <p>
                Operator-authored · Revision {d.postmortem.revision} ·{" "}
                {stamp(d.postmortem.recorded)}
              </p>
              <EventFacts
                entry={d.postmortem}
                wid={wid}
                run={i.run_id}
                name={name}
              />
            </section>
          )}
          {d.pending_actions?.length > 0 && (
            <section className="panel inc-panel">
              <h3>Open follow-up actions</h3>
              {d.pending_actions.map((a) => (
                <div key={a.revision}>
                  <strong>{String(a.payload.title)}</strong>
                  <p>
                    {name(a.payload.owner as string | null)} ·{" "}
                    {String(a.payload.reason)}
                  </p>
                </div>
              ))}
            </section>
          )}
          <section className="panel inc-panel timeline">
            <h3>Incident timeline</h3>
            {events.isPending ? (
              <p role="status">Loading events…</p>
            ) : events.isError ? (
              <p role="alert">Timeline unavailable. {issue(events.error)}</p>
            ) : (
              <ol className="inc-history">
                {events.data.items.map((e) => (
                  <li key={e.revision}>
                    <strong>
                      {label(e.kind)} · r{e.revision}
                    </strong>
                    <small>
                      {stamp(e.recorded)} · {name(e.actor)}
                    </small>
                    <EventFacts
                      entry={e}
                      wid={wid}
                      run={i.run_id}
                      name={name}
                    />
                  </li>
                ))}
              </ol>
            )}
            <div className="inc-pages">
              {after > 0 && (
                <button onClick={() => setAfter(Math.max(0, after - 20))}>
                  Earlier events
                </button>
              )}
              {events.data?.next_after != null && (
                <button
                  onClick={() => setAfter(events.data?.next_after ?? after)}
                >
                  Later events
                </button>
              )}
            </div>
          </section>
        </div>
        {canWrite && (
          <section className="panel inc-panel">
            <h3>Operator workspace</h3>
            <OperatorForm
              key={i.id + "-" + i.revision}
              data={d}
              members={members}
              onSave={(body) => {
                if (submitting.current) return;
                submitting.current = true;
                change.mutate(body);
              }}
              busy={change.isPending || item.isFetching}
              conflict={
                change.error instanceof AccessError &&
                change.error.status === 412
              }
              clearFeedback={change.reset}
              refresh={refresh}
              base={base}
              wid={wid}
            />
            {change.isError && (
              <div role="alert">
                {issue(change.error)}{" "}
                <button type="button" onClick={refresh}>
                  Load latest revision
                </button>
              </div>
            )}
            {change.isSuccess && (
              <p role="status">
                {change.variables.kind === "transition"
                  ? "Moved to " + label(String(change.variables.destination))
                  : change.variables.kind === "snapshot"
                    ? "Evidence captured"
                    : label(
                        String(change.variables.kind).replaceAll("_", " "),
                      ) + " saved"}{" "}
                · r{change.data.incident.revision}
              </p>
            )}
          </section>
        )}
      </div>
    </section>
  );
}

function EventFacts({
  entry: e,
  wid,
  run,
  name,
}: {
  entry: Entry;
  wid: string;
  run: string | null;
  name: (s: string | null) => string;
}) {
  return (
    <>
      {Object.entries(e.payload).map(([k, v]) => {
        if (k === "snapshot" && typeof v === "object" && v && run)
          return (
            <details key={k}>
              <summary>Captured evidence r{e.revision}</summary>
              <EvidencePanel
                evidence={v as Evidence}
                revision={e.revision}
                wid={wid}
                run={run}
              />
            </details>
          );
        if (k === "input" && v && typeof v === "object")
          return (
            <p key={k}>
              {String((v as Record<string, unknown>).description ?? "")}
            </p>
          );
        return (
          <p key={k}>
            <b>{label(k.replaceAll("_", " "))}</b> ·{" "}
            {e.kind === "assignment" && ["previous", "owner"].includes(k)
              ? name(v as string | null)
              : Array.isArray(v)
                ? v.join(", ")
                : String(v ?? "Unavailable")}
          </p>
        );
      })}
    </>
  );
}

function Select({
  title,
  name,
  options,
}: {
  title: string;
  name: string;
  options: string[];
}) {
  return (
    <label>
      {title}
      <select name={name}>
        {options.map((s) => (
          <option key={s} value={s}>
            {label(s)}
          </option>
        ))}
      </select>
    </label>
  );
}
function Field({
  name,
  title,
  initial = "",
}: {
  name: string;
  title: string;
  initial?: string;
}) {
  return (
    <label>
      {title}
      <textarea
        name={name}
        defaultValue={initial}
        minLength={4}
        maxLength={512}
        required
      />
    </label>
  );
}
function OperatorForm({
  data: d,
  members,
  onSave,
  busy,
  conflict,
  clearFeedback,
  refresh,
  base,
  wid,
}: {
  data: Detail;
  members: Member[];
  onSave: (body: Record<string, unknown>) => void;
  busy: boolean;
  conflict: boolean;
  clearFeedback: () => void;
  refresh: () => void;
  base: string;
  wid: string;
}) {
  const i = d.incident;
  const ops: Record<string, string> = {
    ...(d.transitions.length ? { transition: "Change lifecycle state" } : {}),
    ...(i.status !== "closed"
      ? {
          assignment: "Assign responsibility",
          severity: "Change severity",
          note: "Add investigation note",
          tags: "Edit tags",
          response: "Record manual response",
          ...(i.run_id
            ? {
                snapshot: "Capture current evidence",
                assessment: "Record cause assessment",
              }
            : {}),
        }
      : {}),
    ...(["resolved", "closed"].includes(i.status)
      ? { postmortem: "Write postmortem", follow_up: "Create follow-up action" }
      : {}),
    ...(d.pending_actions?.length
      ? { completed: "Complete follow-up action" }
      : {}),
  };
  const [kind, setKind] = useState("");
  const [destination, setDestination] = useState("");
  const [decision, setDecision] = useState("accepted");
  const resolving = kind === "transition" && destination === "resolved";
  return (
    <form
      className="inc-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (
          busy ||
          conflict ||
          !kind ||
          (kind === "transition" && !destination)
        )
          return;
        const fields = Object.fromEntries(new FormData(e.currentTarget));
        const values: Record<string, unknown> = { ...fields, kind };
        if (["assignment", "follow_up"].includes(kind) && !fields.owner)
          values.owner = null;
        if (kind === "completed")
          values.action_revision = Number(fields.action_revision);
        if (kind === "tags")
          values.tags = String(fields.tags)
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean);
        if (kind === "assessment") {
          values.snapshot = d.snapshot_revision;
          values.service =
            decision === "unknown" ? null : fields.service || null;
        }
        onSave(values);
      }}
    >
      <p>
        Current state · <strong>{label(i.status)}</strong> · r{i.revision}
      </p>
      <label>
        Operation
        <select
          required
          disabled={busy || conflict}
          value={kind}
          onChange={(e) => {
            clearFeedback();
            setKind(e.target.value);
            setDestination("");
            setDecision("accepted");
          }}
        >
          <option value="" disabled>
            Choose an operation
          </option>
          {Object.entries(ops).map(([k, v]) => (
            <option value={k} key={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      {kind && (
        <div className="inc-form" key={kind}>
          {kind === "transition" && (
            <label>
              Destination
              <select
                required
                disabled={busy || conflict}
                name="destination"
                value={destination}
                onChange={(e) => {
                  clearFeedback();
                  setDestination(e.target.value);
                }}
              >
                <option value="" disabled>
                  Choose a destination
                </option>
                {d.transitions.map((s) => (
                  <option key={s} value={s}>
                    {label(s)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kind === "follow_up" && (
            <label>
              Follow-up title
              <input name="title" minLength={3} maxLength={120} required />
            </label>
          )}
          {kind === "completed" && (
            <label>
              Open action
              <select name="action_revision">
                {d.pending_actions.map((a) => (
                  <option key={a.revision} value={a.revision}>
                    {String(a.payload.title)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {["assignment", "follow_up"].includes(kind) && (
            <label>
              New assignee
              <select name="owner">
                <option value="self">Myself</option>
                <option value="">Unassigned</option>
                {members
                  .filter((m) => m.role !== "viewer")
                  .map((m) => (
                    <option value={m.id} key={m.id}>
                      {m.display_name}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {kind === "severity" && (
            <Select title="New severity" name="severity" options={levels} />
          )}
          {kind === "tags" && (
            <label>
              Tags, separated by commas
              <input
                name="tags"
                maxLength={256}
                defaultValue={i.tags.join(", ")}
              />
            </label>
          )}
          {kind === "response" && (
            <>
              <label>
                Action title
                <input name="title" minLength={3} maxLength={120} required />
              </label>
              <Select
                title="Target service"
                name="service"
                options={i.services}
              />
              <Select
                title="Verification"
                name="outcome"
                options={[
                  "proposed",
                  "operator-reported",
                  "verified by operator",
                ]}
              />
            </>
          )}
          {kind === "assessment" && (
            <>
              <p>Reviewing snapshot r{d.snapshot_revision}</p>
              <label>
                Assessment
                <select
                  name="decision"
                  value={decision}
                  onChange={(e) => setDecision(e.target.value)}
                >
                  {["accepted", "rejected", "alternative", "unknown"].map(
                    (s) => (
                      <option key={s}>{s}</option>
                    ),
                  )}
                </select>
              </label>
              {decision !== "unknown" && (
                <Select
                  title="Candidate service"
                  name="service"
                  options={
                    decision === "alternative"
                      ? Object.keys(d.latest_snapshot?.health ?? {})
                      : (d.latest_snapshot?.group?.candidates.map(
                          (c) => c.service,
                        ) ?? [])
                  }
                />
              )}
            </>
          )}
          {kind === "snapshot" && (
            <p>
              Save the current observations as a historical snapshot. This keeps
              the state at {label(i.status)}. To collect fresh health samples,
              choose Change lifecycle state → Resolved when eligible.
            </p>
          )}
          {kind === "postmortem" && (
            <>
              <Select
                title="Review stage"
                name="stage"
                options={["draft", "final"]}
              />
              {Object.entries({
                summary: "Incident summary",
                contributing_factors: "Contributing factors",
                lessons: "Lessons learned",
                follow_up: "Preventive follow-up",
              }).map(([k, v]) => (
                <Field
                  key={k}
                  name={k}
                  title={v}
                  initial={String(d.postmortem?.payload[k] ?? "")}
                />
              ))}
            </>
          )}
          {!["snapshot", "tags", "postmortem"].includes(kind) &&
            (kind !== "transition" || destination) && (
              <Field
                key={destination}
                name="reason"
                title={
                  kind === "note"
                    ? "Investigation note"
                    : resolving
                      ? "Resolution summary"
                      : "Reason and evidence"
                }
              />
            )}
        </div>
      )}
      {resolving ? (
        <Resolution
          incident={i}
          base={base}
          wid={wid}
          disabled={busy || conflict}
          refresh={refresh}
          clearFeedback={clearFeedback}
        />
      ) : (
        kind &&
        (kind !== "transition" || destination) && (
          <button className="inc-save" disabled={busy || conflict}>
            {kind === "transition"
              ? "Move to " + label(destination)
              : ops[kind]}
          </button>
        )
      )}
    </form>
  );
}
