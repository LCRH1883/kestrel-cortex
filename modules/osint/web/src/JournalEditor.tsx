import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { journalOutcomes, registerKey, safeWebUrl, submit, type ResearchEntry } from "./data";
import { CitationPicker, type PickedCitation } from "./EntitySources";
import { originalUrl } from "./evidenceData";

interface Props {
  id: number;
  entry?: ResearchEntry;
  original?: number;
  anchor?: number;
  checking: boolean;
  close: () => void;
  saved: (row: ResearchEntry) => void;
}

export function JournalEditor({ id, entry, original, anchor, close, saved, checking }: Props) {
  const cache = useQueryClient();
  const [revision] = useState(entry?.revision);
  const [refs, setRefs] = useState<PickedCitation[]>(() => (entry?.citations ?? []).map(c => ({
    id: c.anchor_id, original_id: c.original_id, description: `${c.filename} · v${c.version} · ${c.locator}`,
  })));
  const [selecting, setSelecting] = useState(!!original);
  const [chosen, setChosen] = useState<PickedCitation | null>(null);
  const [seeded, setSeeded] = useState(!!original);
  const duplicate = refs.some(ref => ref.id === chosen?.id);
  const stale = revision !== entry?.revision;
  const save = useMutation({
    mutationFn: (values: object) => {
      const path = `investigations/${id}/research`;
      return submit<ResearchEntry>(entry ? `${path}/${entry.id}` : path, entry ? "PATCH" : "POST", values);
    },
    onSuccess: row => {
      saved(row);
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
    },
    onError: problem => {
      if (entry && problem instanceof ApiError && [404, 409].includes(problem.status)) {
        void cache.invalidateQueries({ queryKey: registerKey(id, "research") });
      }
    },
  });
  const [error, setError] = useState("");
  function finish(keep: boolean) {
    if (keep && chosen && !duplicate) setRefs([...refs, chosen]);
    setSeeded(false);
    setSelecting(false);
    setChosen(null);
    setError("");
  }
  function store(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (save.isPending || checking || stale) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (values.url && !safeWebUrl(String(values.url))) return setError("Enter a full HTTP or HTTPS address.");
    if (selecting && !chosen) return setError("Select a saved citation or cancel the selection.");
    if (duplicate) return setError("This citation is already linked.");
    const anchor_ids = refs.map(ref => ref.id);
    if (chosen) anchor_ids.push(chosen.id);
    save.mutate({ ...values, revision, anchor_ids });
  }
  const busy = save.isPending || checking;
  return <Dialog title={entry ? "Edit entry" : "Add entry"} close={close} busy={busy}>
    <form onSubmit={store} onChange={() => { setError(""); save.reset(); }}>
      <fieldset className="plain-fields journal-fields" disabled={busy || stale}>
        <label>Title<input name="title" maxLength={240} defaultValue={entry?.title} autoFocus required /></label>
        <label>Query or activity<textarea name="query" rows={2} maxLength={2000} defaultValue={entry?.query}
          placeholder="What did you look for or check?" /></label>
        <label>Source URL<input type="url" name="url" maxLength={2048} defaultValue={entry?.url} placeholder="https://" /></label>
        <label>Outcome<select name="outcome" defaultValue={entry?.outcome ?? "unrecorded"}>
          {Object.entries(journalOutcomes).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select></label>
        <label>Research notes<textarea name="notes" defaultValue={entry?.notes} rows={3}
          placeholder="What did you find? Include limits on any negative result." /></label>
        <label>Next step<textarea name="next_step" maxLength={1000} rows={2} defaultValue={entry?.next_step}
          placeholder="What should be checked next?" /></label>
        <fieldset className="citation-fields">
          <legend>Original evidence (optional)</legend>
          {refs.map(ref => <div className="applied-citation" key={ref.id}>
            <RefLink newTab to={originalUrl(id, ref.original_id, ref.id)}>{ref.description}</RefLink>
            <button type="button" className="quiet" aria-label={`Remove ${ref.description}`}
              onClick={() => setRefs(refs.filter(other => other.id !== ref.id))}>Remove</button>
          </div>)}
          {selecting ? <>
            <CitationPicker id={id} initialOriginal={seeded ? original : undefined}
              initialAnchor={seeded ? anchor : undefined} onChange={setChosen} />
            <div className="compact-actions">
              <button type="button" className="secondary" disabled={!chosen || duplicate}
                onClick={() => finish(true)}>Keep citation</button>
              <button type="button" className="quiet" onClick={() => finish(false)}>Cancel citation</button>
            </div>
          </> : refs.length < 12 ? <button type="button" className="secondary" onClick={() => setSelecting(true)}>Add citation</button> :
            <p>All 12 citations are linked.</p>}
        </fieldset>
      </fieldset>
      {error && <p className="failure" role="alert">{error}</p>}
      {save.isError && <Failure error={save.error} />}
      {stale ? <>
        <p className="failure" role="alert">This entry changed. Reopen it to review the latest version.</p>
        <footer className="form-actions"><button className="secondary" type="button" onClick={close}>Close</button></footer>
      </> : <FormActions busy={busy} close={close} action={entry ? "Save changes" : "Add entry"} />}
    </form>
  </Dialog>;
}
