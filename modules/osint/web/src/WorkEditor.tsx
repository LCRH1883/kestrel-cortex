import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { loadResearchEntry, submit, type ResearchEntry } from "./data";
import { CitationPicker, type PickedCitation } from "./EntitySources";
import { originalUrl } from "./evidenceData";
import { workPath, workPriorities, workStatuses, type WorkDetail, type WorkKind } from "./workData";

interface Props {
  id: number; kind: WorkKind; item?: WorkDetail; original?: number; anchor?: number;
  entry?: ResearchEntry;
  close: () => void; saved: (item: WorkDetail) => void; checking?: boolean;
}

export function JournalWork({ research, ...props }: Props & { research: number }) {
  const source = useQuery({
    queryKey: ["investigations", props.id, "research", research, "work"], gcTime: 0, refetchOnWindowFocus: false,
    queryFn: ({ signal }) => loadResearchEntry(props.id, research, signal),
  });
  if (!source.isSuccess) return <Dialog title="Open journal entry" close={props.close} busy={false}>
    {source.isError ? <Failure error={source.error} retry={() => void source.refetch()} />
      : <p role="status">Checking the journal entry and its evidence…</p>}
  </Dialog>;
  return <WorkEditor {...props} entry={source.data} />;
}

export function WorkEditor({ id, kind, item, entry, original, anchor, close, saved, checking }: Props) {
  const cache = useQueryClient();
  const [journal] = useState(entry);
  const [kept, setKept] = useState<PickedCitation[]>(() => (item?.citations ?? journal?.citations ?? []).map(c => ({
    id: c.anchor_id, original_id: c.original_id, description: `${c.filename} · v${c.version} · ${c.locator}`,
  })));
  const [choosing, setChoosing] = useState(!!original);
  const [chosen, setChosen] = useState<PickedCitation | null>(null);
  const [picker, setPicker] = useState(0);
  const [message, setMessage] = useState("");
  const request = useRef<{ fingerprint: string; id: string } | null>(null);
  const save = useMutation({
    mutationFn: (body: object) => submit<WorkDetail>(workPath(id) + (item ? "/" + item.id : ""), item ? "PATCH" : "POST", body),
    onSuccess: row => {
      saved(row);
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
    },
  });

  const alreadyKept = kept.some(ref => ref.id === chosen?.id);

  function finishPicking(keep: boolean) {
    if (keep && chosen && !alreadyKept) setKept(refs => [...refs, chosen]);
    setChosen(null);
    setChoosing(false);
    setPicker(n => n + 1);
    setMessage("");
  }

  function preserve(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (save.isPending || checking) return;
    const fields = new FormData(event.currentTarget);
    const title = String(fields.get("title") ?? "").trim();
    if (!title) { setMessage(`Enter a title for the ${kind}.`); return; }
    if (choosing && !chosen) { setMessage("Choose a saved citation or cancel the citation selection."); return; }
    if (alreadyKept) { setMessage("This citation is already linked. Select a different one or cancel the selection."); return; }

    const body = {
      ...(journal && { research_id: journal.id, research_revision: journal.revision }),
      kind, title, priority: fields.get("priority"), status: fields.get("status"),
      notes: String(fields.get("notes") ?? "").trim(), next_step: String(fields.get("next_step") ?? "").trim(),
      due_on: fields.get("due_on") || null, follow_up_on: fields.get("follow_up_on") || null,
      anchor_ids: [...kept.map(ref => ref.id), ...(chosen ? [chosen.id] : [])],
    };
    const fingerprint = JSON.stringify(body);
    if (request.current?.fingerprint !== fingerprint) request.current = { fingerprint, id: crypto.randomUUID() };
    setMessage("");
    save.mutate(item ? { ...body, revision: item.revision } : { ...body, request_id: request.current.id });
  }

  return <Dialog title={`${item ? "Edit" : "New"} ${kind}`} busy={save.isPending} close={close}>
    <form onSubmit={preserve} onChange={() => { setMessage(""); save.reset(); }}>
      <fieldset className="plain-fields" disabled={save.isPending || checking}>
        {journal && <p className="metadata">From journal entry · {journal.title}</p>}
        <label>Title<input autoFocus name="title" required maxLength={240} defaultValue={item?.title ??
          (journal?.next_step || journal?.title || "").replace(/\s+/g, " ").slice(0, 240)} /></label>
        <div className="work-field-pair">
          <label>Priority<select name="priority" defaultValue={item?.priority ?? "normal"}>
            {Object.entries(workPriorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label>Status<select name="status" defaultValue={item?.status ?? "open"}>
            {Object.entries(workStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
        </div>
        <div className="work-field-pair">
          <label>Due date<input type="date" name="due_on" defaultValue={item?.due_on ?? ""} /></label>
          <label>Follow-up date<input type="date" name="follow_up_on" defaultValue={item?.follow_up_on ?? ""} /></label>
        </div>
        <label>Next step<textarea name="next_step" rows={2} maxLength={1000} defaultValue={item?.next_step ?? journal?.next_step} /></label>
        <label>Notes<textarea name="notes" rows={3} maxLength={4000} defaultValue={item?.notes} /></label>
        <fieldset className="citation-fields">
          <legend>Original evidence (optional)</legend>
          {kept.map(ref => <div className="applied-citation" key={ref.id}>
            <RefLink newTab to={originalUrl(id, ref.original_id, ref.id)}>{ref.description}</RefLink>
            <button type="button" className="quiet" aria-label={"Remove " + ref.description}
              onClick={() => setKept(refs => refs.filter(other => other.id !== ref.id))}>Remove</button>
          </div>)}
          {choosing ? <>
            <CitationPicker key={picker} id={id} initialOriginal={picker ? 0 : original}
              initialAnchor={picker ? 0 : anchor} onChange={setChosen} />
            {alreadyKept && <p role="status">This citation is already linked.</p>}
            <div className="compact-actions">
              <button type="button" className="secondary" disabled={!chosen || alreadyKept} onClick={() => finishPicking(true)}>Keep citation</button>
              <button type="button" className="quiet" onClick={() => finishPicking(false)}>Cancel citation</button>
            </div>
          </> : kept.length < 12 ? <button type="button" className="secondary" onClick={() => setChoosing(true)}>Add citation</button>
            : <p className="muted">All 12 citations are linked.</p>}
        </fieldset>
      </fieldset>
      {message && <p role="alert" className="failure">{message}</p>}
      {save.isError && <Failure error={save.error} />}
      <FormActions busy={save.isPending || !!checking} close={close} action={item ? "Save changes" : `Create ${kind}`} />
    </form>
  </Dialog>;
}
