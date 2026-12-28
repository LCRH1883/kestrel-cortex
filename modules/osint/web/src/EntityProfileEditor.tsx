import { useId, useRef, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { entityLabel, type Entity } from "./entityData";
import { CitationPicker, type PickedCitation } from "./EntitySources";
import { originalUrl } from "./evidenceData";
import { attributesPath, type EntityAttribute } from "./profileData";

interface EditorProps {
  id: number; members: Entity[]; origin: number; names: string[]; initialName?: string; existing?: EntityAttribute;
  close: () => void; saved: (row: EntityAttribute) => void; onError: (error: Error) => void;
}

export function EntityProfileEditor({ id, members, origin, names, initialName, existing, close, saved, onError }: EditorProps) {
  const listId = useId();
  const [record, setRecord] = useState(existing?.entity_id ?? origin);
  const [kept, setKept] = useState<PickedCitation[]>(() => (existing?.citations ?? []).map(c => ({
    id: c.anchor_id, original_id: c.original_id, description: `${c.filename} · v${c.version} · ${c.locator}`,
  })));
  const [chosen, setChosen] = useState<PickedCitation | null>(null);
  const [picker, setPicker] = useState(0);
  const [message, setMessage] = useState("");
  const request = useRef<{ payload: string; id: string } | null>(null);
  const suggestions = [...new Set([...names, "Address", "Affiliation", "Date", "Identifier", "Role", "Status"])];
  const path = attributesPath(id, record) + (existing ? "/" + existing.id : "");
  const save = useMutation({
    mutationFn: (body: object) => submit<EntityAttribute>(path, existing ? "PATCH" : "POST", body),
    onSuccess: saved, onError,
  });

  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (save.isPending) return;
    const fields = new FormData(e.currentTarget);
    const anchors = [...new Set([...kept.map(c => c.id), ...(chosen ? [chosen.id] : [])])];
    if (!anchors.length || anchors.length > 12) { setMessage("Choose between one and twelve saved citations."); return; }
    const body = {
      name: String(fields.get("name")).trim(), value: String(fields.get("value")).trim(),
      note: String(fields.get("note")).trim(), confidence: fields.get("confidence"), anchor_ids: anchors,
    };
    const payload = JSON.stringify([record, body]);
    if (!request.current || request.current.payload !== payload) request.current = { payload, id: crypto.randomUUID() };
    setMessage("");
    save.mutate(existing ? { ...body, revision: existing.revision } : { ...body, request_id: request.current.id });
  }

  function keepCitation() {
    if (!chosen) return;
    setKept(list => list.some(c => c.id === chosen.id) ? list : [...list, chosen]);
    setChosen(null);
    setPicker(n => n + 1);
  }

  return <Dialog title={existing ? "Edit attribute" : "Add attribute"} busy={save.isPending} close={close}>
    <form onSubmit={preserve} onChange={() => { setMessage(""); save.reset(); }}>
      <fieldset className="plain-fields" disabled={save.isPending}>
        {!existing && members.length > 1 ? <>
          <label>Origin record<select value={record} onChange={e => setRecord(Number(e.target.value))}>
            {members.map(member => <option key={member.id} value={member.id}>{entityLabel(member)}</option>)}
          </select></label>
          <p className="field-hint">This attribute stays with that record if the match is undone.</p>
        </> : <p className="metadata">Origin record · {existing?.entity_label ?? members[0].label} · #{record}</p>}
        <label>Attribute name<input name="name" required maxLength={100} list={listId}
          placeholder="e.g. Address or affiliation" defaultValue={existing?.name ?? initialName} /></label>
        <datalist id={listId}>{suggestions.map(name => <option key={name} value={name} />)}</datalist>
        <label>Value<textarea name="value" rows={2} required maxLength={2000} defaultValue={existing?.value} /></label>
        <label>Confidence<select name="confidence" defaultValue={existing?.confidence ?? "unassessed"}>
          <option value="unassessed">Unassessed</option><option value="low">Low</option>
          <option value="medium">Medium</option><option value="high">High</option>
        </select></label>
        <label>Analyst note (optional)<textarea name="note" rows={2} maxLength={2000} defaultValue={existing?.note} /></label>
        <fieldset className="citation-fields"><legend>Original evidence</legend>
          {kept.map(c => <div className="applied-citation" key={c.id}>
            <RefLink newTab to={originalUrl(id, c.original_id, c.id)}>{c.description}</RefLink>
            <button type="button" className="quiet" onClick={() => setKept(list => list.filter(item => item.id !== c.id))}>Remove</button>
          </div>)}
          {kept.length < 12 && <>
            <CitationPicker key={picker} id={id} onChange={setChosen} />
            <button type="button" className="secondary" disabled={!chosen} onClick={keepCitation}>Keep citation and add another</button>
          </>}
        </fieldset>
      </fieldset>
      {message && <p className="failure" role="alert">{message}</p>}
      {save.isError && <Failure error={save.error} />}
      <FormActions busy={save.isPending} close={close} action="Save attribute" />
    </form>
  </Dialog>;
}

export function RetractAttribute({ id, row, close, retracted, onError }: {
  id: number; row: EntityAttribute; close: () => void; retracted: () => void; onError: (error: Error) => void;
}) {
  const remove = useMutation({
    mutationFn: () => api<void>(`${attributesPath(id, row.entity_id)}/${row.id}?revision=${row.revision}`, { method: "DELETE" }),
    onSuccess: retracted, onError,
  });
  return <Dialog title="Retract attribute?" busy={remove.isPending} close={close}>
    <p>Remove this value from {row.entity_label} (#{row.entity_id})? The original evidence and saved citations will remain.</p>
    <p className="repeat-notice preserve"><strong>{row.name}</strong> · {row.value}</p>
    {remove.isError && <Failure error={remove.error} />}
    <div className="form-actions">
      <button className="secondary" disabled={remove.isPending} onClick={close}>Cancel</button>
      <button className="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>Retract</button>
    </div>
  </Dialog>;
}
