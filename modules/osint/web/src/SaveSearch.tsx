import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { Dialog, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { datasetsKey, datasetsPath, type Dataset } from "./importData";
import { matchUrl, reviewKey, reviewPath, type SearchTarget } from "./reviewData";

interface SearchSeed {
  id: number; query?: string; dataset?: Dataset;
}

export function SaveSearch({ id, query = "", dataset, close }: SearchSeed & { close: () => void }) {
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [target, setTarget] = useState<SearchTarget>(dataset ? "records" : "originals");
  const [term, setTerm] = useState(query);
  const [name, setName] = useState("");
  const datasets = useQuery({
    queryKey: datasetsKey(id), enabled: target === "records",
    queryFn: async ({ signal }) => (await api<{ datasets: Dataset[] }>(datasetsPath(id), { signal })).datasets,
  });
  const save = useMutation({
    mutationFn: (fields: object) => submit<{ id: number }>(reviewPath(id) + "/searches", "POST", fields),
    onSuccess: (search) => {
      void cache.invalidateQueries({ queryKey: reviewKey(id) });
      close();
      navigate(matchUrl(id, search.id));
    },
  });
  function store(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const selected = fields.get("dataset");
    save.mutate({
      query: term.trim(), name: name.trim() || term.trim().slice(0, 100), target,
      ...(selected ? { dataset_id: Number(selected) } : {}), alert_existing: fields.has("existing"),
    });
  }
  return <Dialog title="Save local search" close={close} busy={save.isPending}>
    <form onSubmit={store}>
      <label>Search in<select value={target} onChange={e => setTarget(e.target.value as SearchTarget)}>
        <option value="originals">Original files</option><option value="records">Public records</option>
      </select></label>
      {target === "records" && <>
        {datasets.isError && <Failure error={datasets.error} retry={() => void datasets.refetch()} />}
        {datasets.isSuccess && <label>Dataset<select name="dataset" defaultValue={dataset?.id ?? ""}>
          <option value="">All imported datasets</option>
          {datasets.data.map(row => <option key={row.id} value={row.id}>{row.title} · {row.edition} and related editions</option>)}
        </select></label>}
      </>}
      <label>Search text<input required autoFocus={!query} value={term} onChange={e => setTerm(e.target.value)}
        maxLength={160} placeholder="Name, phrase or identifier" /></label>
      <p className="field-hint">{target === "originals" ?
        "Matches the title, filename, publisher, extracted text or machine transcript. Each file version appears once." :
        "Matches the mapped label, identifier or date. Each matching row appears once per edition."}</p>
      <label>Search name<input autoFocus={!!query} maxLength={100} value={name} onChange={e => setName(e.target.value)}
        placeholder={term.trim().slice(0, 100) || "Optional name"} /></label>
      <label className="check-line"><input type="checkbox" name="existing" />Also send existing matches to New</label>
      <p className="muted">Searches stay in this investigation. Only files you import are checked. No websites are contacted.</p>
      {save.isError && <Failure error={save.error} />}
      <FormActions action="Save search" busy={save.isPending || (target === "records" && !datasets.isSuccess)} close={close} />
    </form>
  </Dialog>;
}

export function SaveSearchButton({ id, query, dataset }: SearchSeed) {
  const [open, setOpen] = useState(false);
  return <><button type="button" className="secondary" onClick={() => setOpen(true)}>Save search</button>
    {open && <SaveSearch id={id} query={query} dataset={dataset} close={() => setOpen(false)} />}</>;
}
