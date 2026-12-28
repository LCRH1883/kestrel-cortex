import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { submit } from "./data";
import { originalUrl, originalsKey, type Anchor, type Original } from "./evidenceData";
import { datasetsPath, datasetsKey, datasetsUrl, type Dataset, type DatasetPage, type DatasetRow } from "./importData";
import { SourceImport } from "./SourceImport";
import { newRecordEntityUrl } from "./entityData";
import { RecordEntityTable } from "./RecordEntityTable";
import { newTimelineUrl } from "./timelineData";
import { SaveSearchButton } from "./SaveSearch";

export function DatasetList({ id }: { id: number }) {
  const list = useQuery({ queryKey: datasetsKey(id), queryFn: async ({ signal }) =>
    (await api<{ datasets: Dataset[] }>(datasetsPath(id), { signal })).datasets });
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  if (list.isFetching || !list.data) return <p role="status">Opening public records…</p>;
  return list.data.length ? <ul className="index-list">{list.data.map(item => <li key={item.id}><RefLink to={originalUrl(id, item.original_id)}>
    <span className="row-main"><strong>{item.title}</strong><span>{item.edition} · {item.row_count.toLocaleString()} records</span></span>
    <span className="row-meta">Version {item.version}</span>
  </RefLink></li>)}</ul> : <Empty title="No public records yet">Import a CSV edition to browse its records and cite individual fields.</Empty>;
}

function RecordDetail({ id, dataset, row, anchor }: { id: number; dataset: Dataset; row: DatasetRow; anchor?: Anchor }) {
  const cache = useQueryClient();
  const [, setParams] = useSearchParams();
  const save = useMutation({ mutationFn: (column: number | null) => submit<Anchor>(`${datasetsPath(id)}/${dataset.id}/rows/${row.number}/cite`, "POST", { column }),
    onSuccess: (citation) => {
      cache.setQueryData<Anchor[]>([...originalsKey(id), dataset.original_id, "anchors"], (old = []) => [...old.filter(a => a.id !== citation.id), citation]);
      setParams({ original: String(dataset.original_id), anchor: String(citation.id) });
    },
  });
  return <><h3>Record {row.number} · {row.label}</h3>
    <dl className="record-values">{dataset.columns.map((column, i) => <div key={i} className={anchor?.csv_column === i ? "cited-field" : undefined}>
      <dt>{column}{anchor?.csv_column === i && <span className="row-meta"> · cited field</span>}</dt>
      <dd>{row.values[i] || <span className="muted">Empty</span>}</dd>
    </div>)}</dl>
    <form className="record-cite" onSubmit={e => { e.preventDefault(); const raw = new FormData(e.currentTarget).get("column"); save.mutate(raw === "" ? null : Number(raw)); }}>
      <label>Evidence to cite<select name="column" defaultValue={anchor?.csv_column ?? ""}>
        <option value="">Entire record</option>{dataset.columns.map((column, i) => <option key={i} value={i}>{column}</option>)}
      </select></label>
      <button className="primary" disabled={save.isPending}>{save.isPending ? "Saving citation…" : "Save record citation"}</button>
    </form>{save.isError && <Failure error={save.error} />}
    <div className="compact-actions">
      <RefLink to={newRecordEntityUrl(id, dataset.id, row.number)}>Create entity from this record</RefLink>
      <RefLink to={newTimelineUrl(id, { dataset: dataset.id, row: row.number })}>Create event from this record</RefLink>
    </div>
  </>;
}

export function DatasetReader({ id, original, selected }: { id: number; original: Original; selected?: Anchor }) {
  const [params, setParams] = useSearchParams();
  const q = params.get("records_q") || "";
  const row = selected?.csv_record || Number(params.get("row")) || null;
  const page = Math.max(1, Number(params.get("records_page")) || 1);
  const detail = useQuery({ queryKey: [...datasetsKey(id), original.id, page, q, row],
    queryFn: ({ signal }) => {
      const fields = row ? new URLSearchParams({ row: String(row) }) : new URLSearchParams({ page: String(page), q });
      return api<DatasetPage>(`${datasetsPath(id)}/${original.id}?${fields}`, { signal });
    },
  });
  const viewParams = (values: Record<string, string> = {}) => new URLSearchParams({ original: String(original.id),
    ...(q ? { records_q: q } : {}), ...(page > 1 ? { records_page: String(page) } : {}), ...values });
  const result = detail.data;
  const dataset = result?.dataset;
  return <section className="text-section records-section"><div className="section-heading"><h2>Public records</h2><RefLink to={datasetsUrl(id)}>All datasets</RefLink></div>
    {detail.isError && <Failure error={detail.error} retry={() => void detail.refetch()} />}
    {detail.isFetching && <p role="status">Opening dataset records…</p>}
    {dataset && result && !detail.isError && !detail.isFetching && <>
      <p className="metadata">Edition {dataset.edition} · {dataset.row_count.toLocaleString()} records</p>
      {row ? <><p className="parent-reference"><RefLink to={`?${viewParams()}`}>Browse dataset rows</RefLink></p>
        {result.rows[0] ? <RecordDetail key={`${row}-${selected?.id || 0}`} id={id} dataset={dataset} row={result.rows[0]} anchor={selected} /> : <Empty title="Record unavailable" />}</>
        : <><form role="search" id="record-search" onSubmit={e => { e.preventDefault(); const term = String(new FormData(e.currentTarget).get("q") || "").trim();
          setParams({ original: String(original.id), ...(term ? { records_q: term } : {}) }); }}>
          <label>Search dataset records<input key={q} type="search" name="q" defaultValue={q} maxLength={160} placeholder="Label, identifier or date" /></label>
        </form>
        <div className="compact-actions"><button className="secondary" type="submit" form="record-search">Search records</button>
          {q && <><SaveSearchButton id={id} query={q} dataset={dataset} />
            <RefLink to={originalUrl(id, original.id)}>Clear record search</RefLink></>}</div>
        {result.rows.length ? <><RecordEntityTable key={`${dataset.id}-${page}-${q}`} id={id} dataset={dataset} rows={result.rows}
          rowUrl={number => `?${viewParams({ row: String(number) })}`} />
          <div className="compact-actions"><span>{result.total.toLocaleString()} {result.total === 1 ? "match" : "matches"} · Page {result.page} of {Math.ceil(result.total / result.page_size)}</span>
            {result.page > 1 && <RefLink to={`?${viewParams({ records_page: String(result.page - 1) })}`}>Previous records</RefLink>}
            {result.page * result.page_size < result.total && <RefLink to={`?${viewParams({ records_page: String(result.page + 1) })}`}>Next records</RefLink>}</div>
        </> : <Empty title="No matching records" />}</>}
      {params.has("recapture") && <SourceImport id={id} kind="dataset" previous={original} priorDataset={dataset} close={() => setParams(viewParams(), { replace: true })} />}
    </>}
  </section>;
}
