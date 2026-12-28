import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure } from "./controls";
import { investigationUrl, submit } from "./data";
import { loadAnchors, loadOriginals, originalUrl, originalsKey } from "./evidenceData";
import { citationLabel, findingsKey, type CitationRole, type Finding, type FindingCitation } from "./reportData";
import { RepeatedCitations } from "./RepeatedCitations";
import type { FindingRepeat } from "./sourceReviewData";

type DraftCitation = Pick<FindingCitation, "anchor_id" | "original_id" | "role" | "capture_side"> & { label: string };
const roles: CitationRole[] = ["supports", "contradicts", "qualifies"];

export function FindingEditor({ id, finding, seed, close }: {
  id: number; finding?: Finding; seed?: { original: number; anchor: number }; close: () => void;
}) {
  const client = useQueryClient();
  const [citations, setCitations] = useState<DraftCitation[]>(() => finding?.citations.map((c) =>
    ({ ...c, label: `${c.filename} · ${c.locator}` })) || []);
  const [fileId, setFileId] = useState(seed?.original || 0);
  const [anchorId, setAnchorId] = useState(seed?.anchor || 0);
  const [role, setRole] = useState<CitationRole>("supports");
  const originals = useQuery({ queryKey: originalsKey(id), queryFn: ({ signal }) => loadOriginals(id, signal) });
  const anchors = useQuery({
    queryKey: [...originalsKey(id), fileId, "anchors"],
    queryFn: ({ signal }) => loadAnchors(id, fileId, signal), enabled: !!fileId,
  });
  const anchor = anchors.data?.find((a) => a.id === anchorId);
  const file = originals.data?.find((o) => o.id === fileId);
  const candidate = anchor && file && !citations.some((c) => c.anchor_id === anchor.id)
    ? { anchor_id: anchor.id, original_id: file.id, role, label: `${file.filename} · ${anchor.locator}` } : undefined;
  const selected = candidate ? [...citations, candidate] : citations;
  const anchorIds = selected.map((c) => c.anchor_id).sort((a, b) => a - b);
  const compare = new Set(selected.map((c) => c.original_id)).size > 1;
  const check = useQuery({
    queryKey: [...findingsKey(id), "check-sources", anchorIds], enabled: compare,
    queryFn: ({ signal }) => api<{ repeats: FindingRepeat[] }>(`investigations/${id}/findings/check-sources`, {
      method: "POST", body: JSON.stringify({ anchor_ids: anchorIds }), signal,
    }),
  });
  const save = useMutation({
    mutationFn: (values: object) => submit<Finding>(`investigations/${id}/findings${finding ? `/${finding.id}` : ""}`, finding ? "PATCH" : "POST", values),
    onSuccess: () => { void client.invalidateQueries({ queryKey: findingsKey(id) }); close(); },
  });
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected.length) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    save.mutate({ ...fields, review_date: fields.review_date || null,
      citations: selected.map(({ anchor_id, role }) => ({ anchor_id, role })) });
  }
  return <Dialog title={finding ? "Edit finding" : "New finding"} close={close} busy={save.isPending}>
    <form onSubmit={onSubmit}>
      <label>Finding title<input required name="title" maxLength={200} defaultValue={finding?.title} autoFocus /></label>
      <label>Finding<textarea required name="body" maxLength={8000} defaultValue={finding?.body} rows={3} /></label>
      <details className="capture-details" open={!!finding?.review_date || !!finding?.rationale || (!!finding && finding.confidence !== "unassessed")}>
        <summary>Confidence and review</summary>
        <label>Confidence<select name="confidence" defaultValue={finding?.confidence || "unassessed"}>
          <option value="unassessed">Unassessed</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
        </select></label><label>Rationale<textarea name="rationale" maxLength={2000} rows={2} defaultValue={finding?.rationale} /></label>
        <label>Review date<input type="date" name="review_date" defaultValue={finding?.review_date || ""} /></label>
      </details>
      <fieldset className="citation-fields"><legend>Cited evidence</legend>
        {citations.map((c) => <div key={c.anchor_id} className="applied-citation">
          <span>{c.capture_side && <strong>{citationLabel(c)} · </strong>}{c.label}</span>
          <select aria-label={`Relationship for citation ${c.anchor_id}`} value={c.role}
            onChange={(e) => setCitations(citations.map((item) => item === c ? { ...item, role: e.target.value as CitationRole } : item))}>
            {roles.map((value) => <option value={value} key={value}>{value}</option>)}
          </select>
          {c.capture_side ? <small>Required for this comparison</small> :
            <button className="quiet" type="button" onClick={() => setCitations(citations.filter((item) => item !== c))}>Remove</button>}
        </div>)}
        {originals.isError && <Failure error={originals.error} retry={() => void originals.refetch()} />}
        <label>Original file<select value={fileId} onChange={(e) => { setFileId(Number(e.target.value)); setAnchorId(0); }}>
          <option value={0}>Choose a file</option>{originals.data?.map((o) => <option value={o.id} key={o.id}>{o.title || o.filename} · v{o.version} · #{o.id}</option>)}
        </select></label>
        {!originals.data?.length && originals.isSuccess && <p><RefLink to={investigationUrl(id, "evidence")}>Save an original file</RefLink> and select a passage to cite.</p>}
        {fileId > 0 && <>
          {anchors.isError && <Failure error={anchors.error} retry={() => void anchors.refetch()} />}
          {anchors.isSuccess && !anchors.data.length && <p><RefLink to={originalUrl(id, fileId)}>Open this file to save a citation</RefLink>.</p>}
          {!!anchors.data?.length && <><label>Saved citation<select value={anchorId} onChange={(e) => setAnchorId(Number(e.target.value))}>
            <option value={0}>Choose a citation</option>{anchors.data.filter((a) => !citations.some((c) => c.anchor_id === a.id)).map((a) =>
              <option key={a.id} value={a.id}>#{a.id} · {a.locator}{a.quote ? ` · ${a.quote.slice(0, 48)}` : ""}</option>)}
          </select></label>
          {candidate && <>{anchor?.quote && <blockquote>{anchor.quote}</blockquote>}
            <label>Relationship<select value={role} onChange={(e) => setRole(e.target.value as CitationRole)}>
              {roles.map((value) => <option value={value} key={value}>{value}</option>)}
            </select></label>
            <button type="button" className="secondary" onClick={() => { setCitations([...citations, candidate]); setAnchorId(0); setFileId(0); setRole("supports"); }}>Add another citation</button>
          </>}</>}
        </>}
      </fieldset>
      {compare && check.isPending && <p role="status">Checking cited sources…</p>}
      {compare && check.isError && <Failure error={check.error} retry={() => void check.refetch()} />}
      {compare && check.isSuccess && <RepeatedCitations id={id} repeats={check.data.repeats} newTab
        files={(originals.data || []).map((f) => ({ original_id: f.id, filename: f.filename }))} />}
      {save.isError && <Failure error={save.error} />}
      <footer className="form-actions"><button className="secondary" type="button" disabled={save.isPending} onClick={close}>Cancel</button>
        <button className="primary" type="submit" disabled={save.isPending || (!candidate && !citations.length)}>{save.isPending ? "Saving…" : "Save finding"}</button></footer>
    </form>
  </Dialog>;
}
