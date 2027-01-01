import { useSearchParams } from "react-router";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { account, type Workspace } from "../../services/identity";
import { issue, useIncidentRead } from "../incidents/data";
import "../incidents/incidents.css";
import "./knowledge.css";

type Doc = {
  title: string;
  category: string;
  service: string;
  tags: string[];
  owner: string;
  reviewed: string;
  body: string;
};
type Card = {
  id: string;
  title: string;
  service: string;
  version: number;
  archived: boolean;
  source: string;
};
type Edition = Omit<Card, "title" | "service"> & {
  document: Doc;
  created: number;
  digest: string;
};
type Hit = {
  doc_id: string;
  version: number;
  title: string;
  section: string;
  start: number;
  excerpt: string;
};
const categories = ["runbook", "procedure", "postmortem", "service-guide"];

export default function Library({
  workspace,
  services,
}: {
  workspace: Workspace;
  services: string[];
}) {
  const base = "/workspaces/" + workspace.id + "/runbooks";
  const [params] = useSearchParams();
  const requested = params.get("book");
  const edition = Number(params.get("edition"));
  const [selection, select] = useState<{ id: string; version: number } | null>(
    requested &&
      /^[\w-]{1,64}$/.test(requested) &&
      Number.isSafeInteger(edition) &&
      edition > 0
      ? { id: requested, version: edition }
      : null,
  );
  const [editing, edit] = useState(false);
  const [query, setQuery] = useState("");
  const [service, setService] = useState("");
  const [category, setCategory] = useState("");
  const list = useIncidentRead<Card[]>(base, "");
  const document = useIncidentRead<Edition>(
    base,
    selection ? "/" + selection.id + "/" + selection.version : "",
    !!selection,
  );
  const search = useMutation({
    mutationFn: () =>
      account<Hit[]>(base + "/search", "POST", {
        query,
        service: service || null,
        category: category || null,
        k: 5,
      }),
  });
  const canEdit = !["demo", "viewer"].includes(workspace.role);
  const e = selection ? document.data : undefined;
  const head = list.data?.find((c) => c.id === selection?.id);
  function open(id: string, version: number) {
    edit(false);
    select({ id, version });
    requestAnimationFrame(() =>
      window.document.getElementById("edition")?.focus(),
    );
    archive.reset();
  }
  function saved(result: Edition) {
    open(result.id, result.version);
    void list.refetch();
    search.reset();
  }
  const archive = useMutation({
    mutationFn: () =>
      account<Edition>(base + "/" + selection!.id + "/archive", "POST", {
        previous: selection!.version,
      }),
    onSuccess: saved,
  });
  return (
    <section className="inc-work kb">
      <header className="inc-head">
        <div>
          <h1>Operational runbooks</h1>
          <p>{workspace.name} · Knowledge library</p>
        </div>
        {canEdit && (
          <button
            onClick={() => {
              select(null);
              edit(true);
            }}
          >
            Create runbook
          </button>
        )}
      </header>
      <form
        className="inc-filters panel inc-panel kb-search"
        onSubmit={(ev) => {
          ev.preventDefault();
          search.mutate();
        }}
      >
        <label>
          Search passages
          <input
            value={query}
            maxLength={160}
            placeholder="Connection acquisition timeout"
            required
            onChange={(ev) => {
              setQuery(ev.target.value);
              search.reset();
            }}
          />
        </label>
        <label>
          Service filter
          <select
            value={service}
            onChange={(ev) => {
              setService(ev.target.value);
              search.reset();
            }}
          >
            <option value="">All services</option>
            {[...new Set(list.data?.map((c) => c.service))].sort().map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Document category
          <select
            value={category}
            onChange={(ev) => {
              setCategory(ev.target.value);
              search.reset();
            }}
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <button disabled={search.isPending}>Search library</button>
      </form>
      {search.isPending && <p role="status">Searching passages…</p>}
      {search.isError && <p role="alert">{issue(search.error)}</p>}
      {search.data && (
        <section
          className="panel inc-panel kb-results"
          tabIndex={0}
          aria-label="Passage results"
        >
          <h2>Matching passages</h2>
          {!search.data.length && <p>No passages match these filters.</p>}
          {search.data.map((hit) => (
            <article key={hit.doc_id + ":" + hit.start}>
              <button
                className="inc-link"
                onClick={() => open(hit.doc_id, hit.version)}
              >
                {hit.title} · {hit.section}
              </button>
              <p>{hit.excerpt}</p>
            </article>
          ))}
        </section>
      )}
      <div className="kb-layout">
        <section className="panel inc-panel kb-catalog">
          <h2>Documents</h2>
          {list.data &&
            !list.data.some((c) => !service || c.service === service) && (
              <p>No documents for this service.</p>
            )}
          {list.isPending ? (
            <p role="status">Loading documents…</p>
          ) : list.isError ? (
            <p role="alert">
              {issue(list.error)}{" "}
              <button onClick={() => void list.refetch()}>Retry library</button>
            </p>
          ) : (
            list.data
              .filter((c) => !service || c.service === service)
              .map((c) => (
                <button
                  aria-pressed={selection?.id === c.id}
                  key={c.id}
                  onClick={() => open(c.id, c.version)}
                >
                  <strong>{c.title}</strong>
                  <small>
                    {c.service} · v{c.version}
                    {c.archived ? " · archived" : ""}
                  </small>
                </button>
              ))
          )}
        </section>
        <section
          id="edition"
          tabIndex={-1}
          className="panel inc-panel"
          aria-label="Document inspector"
        >
          {editing ? (
            <Editor
              key={e?.id ?? "new"}
              base={base}
              edition={e}
              services={services}
              saved={saved}
              cancel={() => edit(false)}
            />
          ) : !selection ? (
            <p>Select a document to inspect its procedure and revision.</p>
          ) : document.isError ? (
            <p role="alert">{issue(document.error)}</p>
          ) : !e ? (
            <p role="status">Loading revision…</p>
          ) : (
            <>
              <div>
                <small>
                  {e.source} · {e.document.category}
                </small>
                <h2>{e.document.title}</h2>
              </div>
              <p>
                {e.document.service} · Reviewed {e.document.reviewed} ·{" "}
                {e.document.owner}
              </p>
              <label>
                Document version
                <select
                  value={e.version}
                  onChange={(ev) => open(e.id, Number(ev.target.value))}
                >
                  {Array.from(
                    { length: head?.version ?? e.version },
                    (_, n) => (
                      <option key={n} value={n + 1}>
                        Version {n + 1}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <p>
                {e.archived ? "Archived" : "Published"} ·{" "}
                {e.document.tags.join(", ")}
              </p>
              <div className="kb-body">
                {e.document.body
                  .split("\n")
                  .map((line, n) =>
                    /^#{1,3} /.test(line) ? (
                      <h3 key={n}>{line.replace(/^#{1,3} /, "")}</h3>
                    ) : (
                      <p key={n}>{line}</p>
                    ),
                  )}
              </div>
              {canEdit &&
                e.source === "Workspace" &&
                !head?.archived &&
                head?.version === e.version && (
                  <div className="inc-links">
                    <button onClick={() => edit(true)}>Edit runbook</button>
                    <button
                      disabled={archive.isPending}
                      onClick={() => archive.mutate()}
                    >
                      Archive version
                    </button>
                  </div>
                )}
              {archive.isError && <p role="alert">{issue(archive.error)}</p>}
            </>
          )}
        </section>
      </div>
    </section>
  );
}

function Editor({
  base,
  edition,
  services,
  saved,
  cancel,
}: {
  base: string;
  edition?: Edition;
  services: string[];
  saved: (e: Edition) => void;
  cancel: () => void;
}) {
  const [id] = useState(() => edition?.id ?? crypto.randomUUID());
  const doc = edition?.document;
  const save = useMutation({
    mutationFn: (document: Doc) =>
      account<Edition>(base, "POST", {
        id,
        previous: edition?.version ?? 0,
        document,
      }),
    onSuccess: saved,
  });
  return (
    <form
      className="inc-form"
      onSubmit={(ev) => {
        ev.preventDefault();
        const v = new FormData(ev.currentTarget);
        const field = (key: string) => String(v.get(key) ?? "");
        save.mutate({
          title: field("title"),
          service: field("service"),
          category: field("category"),
          reviewed: field("reviewed"),
          owner: field("owner"),
          body: field("body"),
          tags: field("tags")
            .split(",")
            .map((x) => x.trim())
            .filter(Boolean),
        });
      }}
    >
      <h2>{doc ? "Edit runbook" : "New runbook"}</h2>
      <label>
        Runbook title
        <input
          name="title"
          defaultValue={doc?.title}
          required
          minLength={3}
          maxLength={120}
        />
      </label>
      <label>
        Applicable service
        <select name="service" defaultValue={doc?.service}>
          {Array.from(
            new Set([...(doc ? [doc.service] : []), ...services]),
          ).map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </label>
      <label>
        Category
        <select name="category" defaultValue={doc?.category}>
          {categories.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
      <label>
        Service owner
        <input
          name="owner"
          defaultValue={doc?.owner}
          minLength={3}
          maxLength={120}
          required
        />
      </label>
      <label>
        Last reviewed
        <input
          type="date"
          name="reviewed"
          defaultValue={doc?.reviewed ?? new Date().toISOString().slice(0, 10)}
          required
        />
      </label>
      <label>
        Incident types and tags (comma separated)
        <input
          name="tags"
          defaultValue={doc?.tags.join(", ")}
          maxLength={200}
        />
      </label>
      <label>
        Procedure text
        <textarea
          rows={10}
          name="body"
          maxLength={6000}
          minLength={12}
          required
          defaultValue={doc?.body}
          placeholder={
            "# Diagnostic steps\nCompare the saved observations with the service baseline."
          }
        />
      </label>
      <div className="inc-links">
        <button disabled={save.isPending}>Save revision</button>
        <button type="button" onClick={cancel}>
          Cancel edit
        </button>
      </div>
      {save.isError && <p role="alert">{issue(save.error)}</p>}
    </form>
  );
}
