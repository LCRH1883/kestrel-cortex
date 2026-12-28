import { countLabel } from "./countLabel";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { submit } from "./data";
import { Failure } from "./controls";
import { originalUrl, originalsKey, type Original } from "./evidenceData";
import { modelLabel, type ModelList } from "./transcriptData";
import { Suggestion, type Candidate } from "./EvidenceAnalysis";

interface Item { id: number; action: string; name: string; source?: number; state: string; count: number }
interface Batch { items: Item[]; more: boolean }
const active = (item: Item) => ["queued", "running", "waiting"].includes(item.state);

function Results({ path, id }: { path: string; id: number }) {
  const results = useQuery({
    queryKey: ["investigations", id, "batch-results", path], gcTime: 0,
    queryFn: ({ signal }) => api<{ items: Candidate[] }>(path, { signal }),
  });
  if (results.isError) return <Failure error={results.error} />;
  return <ul className="dashboard-list">{results.data?.items.map(row =>
    <Suggestion key={row.reading + "-" + row.page_id + "-" + row.start} id={id} row={row} />)}</ul>;
}

export function BackgroundWork({ id, files }: { id: number; files: Original[] }) {
  const [open, setOpen] = useState(false);
  const [action, setAction] = useState("entities");
  const [model, setModel] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [page, setPage] = useState(1);
  const [confirm, setConfirm] = useState(0);
  const [view, setView] = useState(0);
  const path = "investigations/" + id + "/jobs";
  const client = useQueryClient();
  const jobs = useQuery({
    queryKey: ["investigations", id, "jobs", page], gcTime: 0, enabled: open,
    queryFn: ({ signal }) => api<Batch>(path + "?page=" + page, { signal }),
    refetchInterval: query => open && query.state.data?.items.some(active) ? 3000 : false,
  });
  const models = useQuery({
    queryKey: ["speech-models"], enabled: open && action === "speech",
    queryFn: ({ signal }) => api<ModelList>("speech-models", { signal }),
  });
  const available = models.data?.models.filter(m => m.state === "ready") ?? [];
  const batch = useMutation({
    mutationFn: () => submit<{ queued: number }>(path, "POST", { action, sources: selected,
      model: action === "speech" ? model : undefined }),
    onSuccess: () => { setSelected([]); setPage(1); void jobs.refetch(); },
  });
  const update = useMutation({
    mutationFn: ({ item, method }: { item: Item; method: "POST" | "DELETE" }) =>
      api(path + "/" + item.id, { method }),
    onSuccess: () => { setConfirm(0); setView(0); void jobs.refetch(); },
  });
  const missing = jobs.data?.items.some(i => i.action === "import" && i.source && !files.some(f => f.id === i.source));
  useEffect(() => {
    if (missing) void client.invalidateQueries({ queryKey: originalsKey(id) });
  }, [missing, client, id]);
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Background work and batch processing</summary>
    {open && <>
      <p>Select up to 50 originals. The local worker continues after you close the window while Docker runs.
        Incompatible files and jobs already queued are skipped. Run entity extraction after OCR or transcription finishes.</p>
      <div className="compact-actions">
        <label>Process<select value={action} onChange={e => { setAction(e.target.value); batch.reset(); }}>
          <option value="entities">Suggest entities</option><option value="ocr">Recognize scanned text</option>
          <option value="speech">Transcribe recordings</option>
        </select></label>
        {action === "speech" && <label>Local model<select value={model} onChange={e => setModel(e.target.value)}>
          <option value="">{available.length ? "Select installed model" : "Install a model from a recording first"}</option>
          {available.map(m => <option key={m.name} value={m.name}>{modelLabel(m.name)}</option>)}
        </select></label>}
        <button onClick={() => setSelected(files.slice(0, 50).map(f => f.id))}>Select first {Math.min(files.length, 50)}</button>
        <button onClick={() => setSelected([])}>Clear</button>
      </div>
      <div className="batch-items">{files.map(file => <label className="check-line" key={file.id}>
        <input type="checkbox" checked={selected.includes(file.id)}
          disabled={selected.length >= 50 && !selected.includes(file.id)}
          onChange={e => setSelected(e.target.checked ? [...selected, file.id] : selected.filter(v => v !== file.id))} />
        {file.filename} · #{file.id}</label>)}</div>
      <button className="primary" disabled={batch.isPending || !selected.length || (action === "speech" && !model)}
        onClick={() => batch.mutate()}>Queue selected ({selected.length})</button>
      {batch.data && <p role="status">{countLabel(batch.data.queued, "job")} queued</p>}
      {[batch.error, jobs.error, update.error, models.error].map((e, i) => e && <Failure key={i} error={e} />)}
      <h3>Job history</h3>
      <div className="compact-actions">
        <button onClick={() => void jobs.refetch()}>Refresh</button>
        {page > 1 && <button onClick={() => setPage(page - 1)}>Previous</button>}
        {jobs.data?.more && <button onClick={() => setPage(page + 1)}>Next</button>}
      </div>
      <ul className="dashboard-list">{jobs.data?.items.map(job => <li key={job.id}>
        <div className="compact-actions">
          {job.source ? <RefLink to={originalUrl(id, job.source)}>{job.name}</RefLink> : job.name}
          <span>{job.action} · {job.state}</span>
          {job.action === "entities" && !active(job) && !!job.count &&
            <button onClick={() => setView(view === job.id ? 0 : job.id)}>{countLabel(job.count, "suggestion")}{job.state === "limited" && " (limit reached)"}</button>}
          {["stopped", "stalled", "failed", "waiting"].includes(job.state) &&
            <button disabled={update.isPending} onClick={() => update.mutate({ item: job, method: "POST" })}>Resume</button>}
          {job.state !== "running" && (confirm === job.id ? <>
            <span>{job.source ? "Remove this job from history? Saved evidence stays." : "Delete the staged upload?"}</span>
            <button disabled={update.isPending} onClick={() => update.mutate({ item: job, method: "DELETE" })}>
              {job.source ? "Remove job" : "Discard upload"}</button>
            <button onClick={() => setConfirm(0)}>Keep</button>
          </> : <button onClick={() => setConfirm(job.id)}>{active(job) ? "Cancel" : "Dismiss"}</button>)}
        </div>
        {view === job.id && <Results path={path + "/" + job.id} id={id} />}
      </li>)}</ul>
    </>}
  </details>;
}
