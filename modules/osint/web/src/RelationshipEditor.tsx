import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure } from "./controls";
import { submit } from "./data";
import { relationshipsPath, relationshipUrl, type Relationship } from "./entityData";
import { originalUrl } from "./evidenceData";
import { EntitySearch } from "./EntitySearch";
import { CitationPicker, type PickedCitation } from "./EntitySources";

export function RelationshipEditor({ id, source, original, anchor, existing, close }: {
  id: number; source?: number; original?: number; anchor?: number; existing?: Relationship; close: () => void;
}) {
  const [from, setFrom] = useState(existing?.source.id || source || 0);
  const [to, setTo] = useState(existing?.target.id || 0);
  const [saved, setSaved] = useState<PickedCitation[]>(existing?.citations.map(c => ({
    id: c.anchor_id, original_id: c.original_id, description: c.filename + " · v" + c.version + " · " + c.locator,
  })) || []);
  const [pending, setPending] = useState<PickedCitation | null>(null);
  const [picker, setPicker] = useState(0);
  const [fieldError, setFieldError] = useState("");
  const request = useRef<string | null>(null);
  const cache = useQueryClient();
  const go = useNavigate();
  const save = useMutation({
    mutationFn: (body: object) => submit<Relationship>(relationshipsPath(id) + (existing ? "/" + existing.id : ""), existing ? "PATCH" : "POST", body),
    onSuccess: link => { if (existing) close(); void cache.invalidateQueries({ queryKey: ["investigations", id] }); go(relationshipUrl(id, link.id), { replace: true }); },
  });
  function addCitation() {
    if (!pending) return;
    setSaved(list => list.some(c => c.id === pending.id) ? list : [...list, pending]);
    setPending(null);
    setPicker(n => n + 1);
  }
  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    const anchors = [...new Set([...saved.map(c => c.id), ...(pending ? [pending.id] : [])])];
    if (!from || !to) { setFieldError("Choose both a source and a target."); return; }
    if (!existing && from === to) { setFieldError("Choose two different records."); return; }
    if (!anchors.length) { setFieldError("Select a saved citation from an original file."); return; }
    request.current ??= crypto.randomUUID();
    setFieldError("");
    save.mutate({ ...(!existing && { request_id: request.current, source_id: from, target_id: to }),
      kind: String(fields.get("kind")).trim(), note: String(fields.get("note")).trim(), confidence: fields.get("confidence"), anchor_ids: anchors });
  }
  return <Dialog title={existing ? "Edit relationship" : "New relationship"} busy={save.isPending} close={close}>
    <form onSubmit={preserve} onChange={() => { request.current = null; save.reset(); setFieldError(""); }}>
      <fieldset className="plain-fields" disabled={save.isPending}>
        {existing ? <p className="metadata">From {existing.source.label} (#{from}) to {existing.target.label} (#{to})</p>
          : <EntitySearch id={id} value={from} onChange={setFrom} label="Source entity" omit={to} />}
        <label>Relationship<input name="kind" required maxLength={80} defaultValue={existing?.kind} placeholder="e.g. supplies" /></label>
        {!existing && <EntitySearch id={id} value={to} onChange={setTo} label="Target entity" omit={from} />}
        <label>Confidence<select name="confidence" defaultValue={existing?.confidence || "unassessed"}>
          <option value="unassessed">Unassessed</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
        </select></label>
        <label>Analyst note (optional)<textarea name="note" rows={2} maxLength={2000} defaultValue={existing?.note} /></label>
        <fieldset className="citation-fields"><legend>Original evidence</legend>
          {saved.map(c => <div className="applied-citation" key={c.id}>
            <RefLink newTab to={originalUrl(id, c.original_id, c.id)}>{c.description}</RefLink>
            <button type="button" className="quiet" onClick={() => { request.current = null; setSaved(list => list.filter(item => item.id !== c.id)); }}>Remove</button>
          </div>)}
          <CitationPicker key={picker} id={id} onChange={setPending} initialOriginal={picker ? 0 : original} initialAnchor={picker ? 0 : anchor} />
          <button type="button" className="secondary" disabled={!pending} onClick={addCitation}>Keep citation and add another</button>
        </fieldset>
      </fieldset>
      {fieldError && <p className="failure" role="alert">{fieldError}</p>}{save.isError && <Failure error={save.error} />}
      <footer className="form-actions"><button type="button" className="secondary" disabled={save.isPending} onClick={close}>Cancel</button>
        <button type="submit" className="primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save relationship"}</button></footer>
    </form>
  </Dialog>;
}
