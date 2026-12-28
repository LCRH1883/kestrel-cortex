import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure } from "./controls";
import { submit } from "./data";
import { entitiesPath, entityUrl, kindNames, type Entity } from "./entityData";
import { originalUrl } from "./evidenceData";
import { datasetsPath, type DatasetPage } from "./importData";
import { CitationPicker, type PickedCitation } from "./EntitySources";

export function EntityEditor({ id, original, anchor, dataset, row, close }: {
  id: number; original: number; anchor: number; dataset: number; row: number; close: () => void;
}) {
  const fromRow = dataset > 0 && row > 1;
  const selected = useQuery({ queryKey: ["investigations", id, "datasets", dataset, "entity-row", row],
    queryFn: ({ signal }) => api<DatasetPage>(`${datasetsPath(id)}/${dataset}?row=${row}`, { signal }), enabled: fromRow });
  const [citation, setCitation] = useState<PickedCitation | null>(null);
  const [extraProof, setExtraProof] = useState(false);
  const [identifierCitation, setIdentifierCitation] = useState<PickedCitation | null>(null);
  const request = useRef<string | null>(null);
  const cache = useQueryClient();
  const navigate = useNavigate();
  const save = useMutation({
    mutationFn: (values: object) => submit<Entity>(entitiesPath(id) + (fromRow ? "/from-record" : ""), "POST", values),
    onSuccess: entity => { void cache.invalidateQueries({ queryKey: ["investigations", id] }); navigate(entityUrl(id, entity.id), { replace: true }); },
  });
  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    request.current ??= crypto.randomUUID();
    const namespace = fields.namespace?.trim();
    if (fromRow) {
      save.mutate({ dataset_id: dataset, record: row, kind: fields.kind, ...(namespace && { namespace }) });
    } else if (citation) {
      save.mutate({ request_id: request.current, kind: fields.kind, label: fields.label.trim(), anchor_id: citation.id,
        aliases: (fields.aliases || "").split("\n").map(a => a.trim()).filter(Boolean),
        namespace: namespace || "", identifier: (fields.identifier || "").trim(),
        ...(extraProof && identifierCitation && { identifier_anchor_id: identifierCitation.id }) });
    }
  }
  const record = selected.isSuccess ? selected.data.rows[0] : undefined;
  return <Dialog title={fromRow ? "Create entity from record" : "Create entity"} close={close} busy={save.isPending}>
    <form onSubmit={preserve} onChange={() => { request.current = null; save.reset(); }}>
      <fieldset disabled={save.isPending} className="plain-fields">
        {fromRow && <>{selected.isError && <Failure error={selected.error} />}{selected.isPending && <p role="status">Opening record…</p>}
          {selected.isSuccess && record && <div className="entity-seed"><h3>{record.label}</h3>
            {record.identifier && <p>Identifier · {record.identifier}</p>}
            <RefLink newTab to={originalUrl(id, selected.data.dataset.original_id) + "&row=" + row}>{selected.data.dataset.filename} · {selected.data.dataset.edition} · Record {row}</RefLink>
          </div>}</>}
        <label>Entity type<select required name="kind" defaultValue=""><option disabled value="">Choose a type</option>
          {Object.entries(kindNames).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
        {!fromRow && <><label>Entity name<input required name="label" maxLength={240} /></label>
          <CitationPicker id={id} initialOriginal={original} initialAnchor={anchor} onChange={setCitation} />
          <label>Aliases, one per line <span className="optional">(optional)</span><textarea name="aliases" rows={2} /></label>
          <label>Identifier <span className="optional">(optional)</span><input name="identifier" maxLength={240} /></label></>}
        {(!fromRow || record?.identifier) && <label>Identifier namespace {fromRow && <span className="optional">(optional)</span>}
          <input name="namespace" placeholder="e.g. National company register" maxLength={512} /></label>}
        {!fromRow && <><label className="check-line"><input type="checkbox" checked={extraProof} onChange={e => setExtraProof(e.target.checked)} />Use a separate citation for the identifier</label>
          {extraProof && <CitationPicker id={id} label="Identifier citation" onChange={setIdentifierCitation} />}</>}
      </fieldset>
      {save.isError && <Failure error={save.error} />}
      <footer className="form-actions"><button type="button" className="secondary" onClick={close} disabled={save.isPending}>Cancel</button>
        <button className="primary" disabled={save.isPending || (fromRow ? !record : !citation || (extraProof && !identifierCitation))}>{save.isPending ? "Saving…" : "Save entity"}</button></footer>
    </form>
  </Dialog>;
}
