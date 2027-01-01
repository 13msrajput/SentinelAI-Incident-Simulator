import { useRef, useState } from "react";
import { account, AccessError } from "../../services/identity";

function download(name: string, body: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function Transfer({
  base,
  scope,
  run,
  application,
  refresh,
}: {
  base: string;
  scope: string;
  run?: string;
  application: boolean;
  refresh: () => void;
}) {
  const [busy, setBusy] = useState(false),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [cursor, setCursor] = useState(""),
    [page, setPage] = useState(1),
    [done, setDone] = useState(false);
  const [features, setFeatures] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  async function perform(fn: () => Promise<string>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      setStatus(await fn());
    } catch (e) {
      setError(
        e instanceof AccessError
          ? "Request failed (HTTP " + e.status + ")."
          : e instanceof Error
            ? e.message
            : "Transfer failed.",
      );
    } finally {
      setBusy(false);
    }
  }
  async function exportPage() {
    const params = new URLSearchParams(scope);
    if (cursor) params.set("cursor", cursor);
    if (features) params.set("features_only", "true");
    const result = await account<{
      items: unknown[];
      next_cursor: string | null;
    }>(base + "/telemetry/export?" + params);
    download("sentinel-observations-" + page + ".json", {
      events: result.items,
    });
    setCursor(result.next_cursor ?? "");
    setPage(page + 1);
    setDone(!result.next_cursor);
    return "Downloaded " + result.items.length + " observations.";
  }
  async function importFile() {
    const f = file.current?.files?.[0];
    if (!f || f.size > 250000)
      throw new Error("Select a CSV or JSON file under 250 kB.");
    const format = f.name.toLowerCase().endsWith(".csv") ? "csv" : "json";
    const data = { format, content: await f.text() };
    if (new TextEncoder().encode(JSON.stringify(data)).length > 262144)
      throw new Error("Split this file into smaller batches.");
    const r = await account<{ accepted: number; duplicates: number }>(
      base + "/telemetry/imports",
      "POST",
      data,
    );
    refresh();
    return r.accepted + " accepted · " + r.duplicates + " duplicates.";
  }
  return (
    <details className="panel transfer">
      <summary>Import and export</summary>
      <fieldset disabled={busy}>
        <label>
          <input
            type="checkbox"
            checked={features}
            onChange={(e) => {
              setFeatures(e.target.checked);
              setPage(1);
              setDone(false);
              setCursor("");
            }}
          />{" "}
          Metric features only
        </label>
        <button disabled={done} onClick={() => void perform(exportPage)}>
          Download observation page {page}
        </button>
        {done && (
          <button
            onClick={() => {
              setDone(false);
              setCursor("");
              setPage(1);
            }}
          >
            Start new export
          </button>
        )}
        {run && (
          <button
            onClick={() =>
              void perform(async () => {
                download(
                  "sentinel-run-manifest.json",
                  await account(base + "/simulation-runs/" + run + "/manifest"),
                );
                return "Downloaded evaluator manifest.";
              })
            }
          >
            Download run manifest
          </button>
        )}
        {application && (
          <>
            <label>
              Application events · up to 100 per file
              <input ref={file} type="file" accept=".json,.csv" />
            </label>
            <button onClick={() => void perform(importFile)}>
              Import events
            </button>
          </>
        )}
        {status && <p role="status">{status}</p>}
        {error && <p role="alert">{error}</p>}
      </fieldset>
    </details>
  );
}
