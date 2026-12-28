import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { submit } from "./data";
import { Failure } from "./controls";
import { reportDraftKey, type ReportDraft } from "./reportDraft";

type Version = ReportDraft & { draft: string; revision: number; saved: string };
type List = { items: Version[] };

export function DraftShelf({ id, working, title, change, busy }: {
  id: number; working: ReportDraft; title: string; change: () => void; busy: boolean;
}) {
  const client = useQueryClient();
  const key = reportDraftKey(client, id);
  const path = "investigations/" + id + "/drafts";
  const index = useQuery({
    queryKey: ["investigations", id, "draft-list"], gcTime: 0,
    queryFn: ({ signal }) => api<List>(path, { signal }),
  });
  const versions = useQuery({
    queryKey: ["investigations", id, "versions", working.draft, working.revision],
    enabled: !!working.draft && !!working.revision, gcTime: 0,
    queryFn: ({ signal }) => api<List>(path + "?draft=" + working.draft, { signal }),
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const running = useRef(false);
  const dirty = !!working.dirty;
  const locked = busy || saving || (dirty && !error);

  function switchTo(next: ReportDraft) {
    change();
    setError(undefined);
    client.setQueryData(key, next);
  }

  useEffect(() => {
    if (!dirty || saving || error) return;
    const save = () => {
      if (running.current) return;
      running.current = true;
      setSaving(true);
      const draft = working.draft ?? crypto.randomUUID();
      const payload = { title, findings: working.findings, template: working.template ?? "standard",
        summary: working.summary ?? "", draft, revision: working.revision ?? 0 };
      void submit<{ revision: number }>(path, "POST", payload).then(({ revision }) => {
        client.setQueryData<ReportDraft>(key, prev => {
          if (!prev || prev.draft !== working.draft || prev.revision !== working.revision) return prev;
          return { ...prev, draft, revision, dirty: prev !== working };
        });
        void client.invalidateQueries({ queryKey: ["investigations", id, "draft-list"] });
      }).catch(setError).finally(() => { running.current = false; setSaving(false); });
    };
    const timer = window.setTimeout(save, 600);
    return () => {
      window.clearTimeout(timer);
      if (client.getQueryData(key) === working && !running.current) save();
    };
  }, [working, dirty, saving, error, path, title, client, id]);

  const latest = index.isSuccess ? index.data.items : [];
  return <section className="text-section">
    <div className="compact-actions">
      <label>Saved drafts<select disabled={locked} value={working.draft ?? ""}
        onChange={e => {
          const version = latest.find(v => v.draft === e.target.value);
          if (version) switchTo(version);
        }}>
        <option value="" disabled>Choose a draft</option>
        {latest.map(row => <option key={row.draft} value={row.draft}>
          {row.title || "Untitled"} · {new Date(row.saved).toLocaleString()}</option>)}
      </select></label>
      <button disabled={locked} onClick={() => switchTo({ findings: [] })}>New draft</button>
      <button disabled={busy || saving} onClick={() => switchTo({ ...working, draft: crypto.randomUUID(),
        revision: 0, title: (title + " (copy)").slice(0, 200), dirty: true })}>Save as copy</button>
      {!!working.revision && versions.isSuccess && versions.data.items.length > 1 &&
        <label>Restore version<select disabled={locked} value="" onChange={e => {
          const old = versions.data?.items.find(v => v.revision === Number(e.target.value));
          if (old) switchTo({ ...old, revision: working.revision, dirty: true });
        }}>
          <option value="" disabled>Choose an earlier version</option>
          {versions.data.items.filter(v => v.revision < working.revision!).map(v =>
            <option key={v.revision} value={v.revision}>#{v.revision} · {new Date(v.saved).toLocaleString()}</option>)}
        </select></label>}
    </div>
    <p role="status">{error ? "Unsaved changes" : dirty || saving ? "Saving draft…" :
      working.revision ? "Saved · version " + working.revision : "Editing creates a draft. The last 30 versions are kept."}</p>
    {error ? <><Failure error={error} /><button onClick={() => setError(undefined)}>Retry save</button></> : null}
    {index.isError && <Failure error={index.error} />}
    {versions.isError && <Failure error={versions.error} />}
  </section>;
}
