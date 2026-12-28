import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { entityUrl, kindNames } from "./entityData";
import { originalsKey } from "./evidenceData";
import { datasetsPath, type Dataset, type DatasetRow } from "./importData";

interface AddedRecords { entities: { id: number; record: number; label: string; created: boolean }[] }

export function RecordEntityTable({ id, dataset, rows, rowUrl }: {
  id: number; dataset: Dataset; rows: DatasetRow[]; rowUrl: (number: number) => string;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const [editing, setEditing] = useState(false);
  const cache = useQueryClient();
  const save = useMutation({
    mutationFn: (values: object) => submit<AddedRecords>(`${datasetsPath(id)}/${dataset.id}/entities`, "POST", values),
    onSuccess: () => {
      setEditing(false);
      setSelected([]);
      void cache.invalidateQueries({ queryKey: ["investigations", id, "entities"] });
      void cache.invalidateQueries({ queryKey: [...originalsKey(id), dataset.original_id, "anchors"] });
    },
  });
  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    save.mutate({ records: selected, kind: form.get("kind"), namespace: String(form.get("namespace") || "").trim() });
  }
  return <>
    <div className="records-scroll" role="region" aria-label="Public record rows" tabIndex={0}><table className="records-table">
      <thead><tr><th>Select</th><th>Record</th><th>{dataset.columns[dataset.mapping.label]}</th>
        {dataset.mapping.identifier !== null && <th>{dataset.columns[dataset.mapping.identifier]}</th>}
        {dataset.mapping.date !== null && <th>{dataset.columns[dataset.mapping.date]}</th>}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.number}>
        <td><input type="checkbox" aria-label={`Select record ${row.number}`} checked={selected.includes(row.number)}
          onChange={e => setSelected(e.target.checked ? [...selected, row.number] : selected.filter(n => n !== row.number))} /></td>
        <th scope="row"><RefLink to={rowUrl(row.number)}>Record {row.number}</RefLink></th><td>{row.label}</td>
        {dataset.mapping.identifier !== null && <td>{row.identifier}</td>}{dataset.mapping.date !== null && <td>{row.date}</td>}
      </tr>)}</tbody>
    </table></div>
    <div className="compact-actions"><button type="button" className="secondary" disabled={!selected.length}
      onClick={() => { save.reset(); setEditing(true); }}>Add selected records as entities{selected.length > 0 && ` (${selected.length})`}</button></div>
    {save.isSuccess && <section><h3>Entities from selected records</h3>
      <ul>{save.data.entities.map(entity => <li key={entity.id}><RefLink to={entityUrl(id, entity.id)}>
        {entity.label} · Record {entity.record} · #{entity.id}</RefLink>{!entity.created && " (already added)"}</li>)}</ul></section>}
    {editing && <Dialog title="Add selected records as entities" close={() => setEditing(false)} busy={save.isPending}>
      <form onSubmit={preserve}><fieldset disabled={save.isPending} className="plain-fields">
        <p>{selected.length} selected. Each record keeps its own entity and source citations.</p>
        <label>Entity type<select name="kind" required defaultValue=""><option value="" disabled>Choose a type</option>
          {Object.entries(kindNames).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}</select></label>
        {dataset.mapping.identifier !== null && <label>Identifier namespace (optional)<input name="namespace" maxLength={512}
          placeholder="e.g. National company register" /></label>}
      </fieldset>{save.isError && <Failure error={save.error} />}
        <FormActions busy={save.isPending} close={() => setEditing(false)} action="Add entities" /></form>
    </Dialog>}
  </>;
}
