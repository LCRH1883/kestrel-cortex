import { startTransition, useOptimistic, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/http";
import { ArrowLeftOutlined, DownloadOutlined, ReloadOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { originalUrl } from "./evidenceData";
import {
  columnLink, csvPath, exportKinds, maxCsvRecords, recordLinks,
  type CsvOption, type CsvOptions, type CsvPreview, type ExportKind,
} from "./exportData";
import { PageButtons } from "./PageButtons";
import { AnalysisTabs } from "./SectionTabs";
import "./CsvExportPage.css";

type Selection = { id: number; kind: ExportKind; ids: number[] };

function PreviewTable({ id, table }: { id: number; table: CsvPreview }) {
  const [page, setPage] = useState(1);
  const size = 25;
  const rows = table.rows.slice((page - 1) * size, page * size);
  return <>
    <div key={page} className="records-scroll" tabIndex={0} role="region" aria-label="Scrollable export data">
      <table className="records-table" aria-label="CSV contents">
        <thead><tr>{table.columns.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{table.columns.map((column, index) => {
          const url = columnLink(id, table, row, column);
          return <td key={column}>{url ? <RefLink to={url}>{row[index]}</RefLink> : row[index]}</td>;
        })}</tr>)}</tbody>
      </table>
    </div>
    <PageButtons page={page} size={size} total={table.rows.length} onChange={setPage} label="CSV preview" />
  </>;
}

function Preview({ id, kind, ids, edit }: Selection & { edit: () => void }) {
  const preview = useQuery({
    queryKey: ["investigations", id, "csv", "preview", kind, ids],
    queryFn: ({ signal }) => api<CsvPreview>(csvPath(id) + "/preview", {
      method: "POST", signal, body: JSON.stringify({ kind, ids }),
    }),
    gcTime: 0, retry: false, refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  const table = preview.isSuccess && !preview.isFetching ? preview.data : undefined;
  return <section aria-label="CSV preview">
    <div className="csv-controls">
      <button className="secondary" onClick={edit}><ArrowLeftOutlined /> Edit selection</button>
      {table && <a className="button-link csv-download" href={table.download_url} download><DownloadOutlined /> Download CSV</a>}
    </div>
    {preview.isFetching && <p role="status">Checking the selected records and their original files…</p>}
    {preview.isError && <>
      {preview.error instanceof ApiError && preview.error.status === 404
        ? <p className="failure" role="alert">A record or its evidence is unavailable for export. Edit the selection and check report sharing on each linked original.</p>
        : <Failure error={preview.error} />}
      <button className="secondary" onClick={() => void preview.refetch()}>Check again</button>
    </>}
    {table && <>
      <h2>{exportKinds[kind]} · CSV preview</h2>
      <p className="csv-hint">{ids.length} selected · {table.rows.length} {table.rows.length === 1 ? "row" : "rows"} · {table.original_count} original {table.original_count === 1 ? "file" : "files"}</p>
      <p>Each row cites one source for a selected record or a linked record. Scroll across to check the original ID, locator and SHA-256.</p>
      <PreviewTable key={table.preview_token} id={id} table={table} />
      <p className="csv-hint">A leading apostrophe protects formula-like text in spreadsheets. Download checks the selection, original files and permissions again.</p>
    </>}
  </section>;
}

function Option({ id, kind, item, checked, full, toggle }: {
  id: number; kind: ExportKind; item: CsvOption; checked: boolean; full: boolean; toggle: () => void;
}) {
  const blocked = item.blocked.length > 0;
  return <li className={checked ? "csv-picked" : ""}>
    <input type="checkbox" aria-label={`Select ${item.title} · #${item.id}`} checked={checked}
      disabled={!checked && (blocked || full)} onChange={toggle} />
    <div>
      <RefLink to={recordLinks[kind](id, item.id)}>{item.title}</RefLink>
      <p className="csv-detail">{[`#${item.id}`, item.label, item.confidence && `Confidence · ${item.confidence}`,
        `${item.citations} ${item.citations === 1 ? "citation" : "citations"}`].filter(Boolean).join(" · ")}</p>
      {blocked && <div className="csv-blocked">
        <strong>Report sharing required</strong>
        {item.blocked.map(file => <RefLink key={file.id} to={originalUrl(id, file.id)}>
          {file.filename} · v{file.version} · #{file.id}
        </RefLink>)}
      </div>}
    </div>
  </li>;
}

function Picker({ id, kind, ids: saved }: Selection) {
  const [ids, setIds] = useOptimistic(saved);
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const page = params.get("page") ?? "1";
  const options = useQuery({
    queryKey: ["investigations", id, "csv", "choices", kind, q, page],
    queryFn: ({ signal }) => api<CsvOptions>(csvPath(id) + "?" + new URLSearchParams({ kind, q, page }), { signal }),
    gcTime: 0, refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  const data = options.isSuccess && !options.isFetching ? options.data : undefined;
  const available = data?.items.filter(r => !r.blocked.length && !ids.includes(r.id)).map(r => r.id) ?? [];
  const hasBlocked = data?.items.some(r => r.blocked.length > 0);
  function update(fields: Record<string, string>, replace = false) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(fields)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace });
  }
  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = String(new FormData(event.currentTarget).get("q") ?? "").trim();
    update({ q: term, page: "" });
  }
  function select(next: number[]) {
    startTransition(() => {
      setIds(next);
      update({ pick: next.join(",") }, true);
    });
  }
  return <>
    <p className="section-lead">Choose one record type per file. The CSV includes citations for linked records. Private notes and source excerpts stay in the investigation.</p>
    <form className="csv-filters" role="search" aria-label="Filter export records" onSubmit={filter}>
      <label>Record type<select value={kind} onChange={e => setParams({ view: "export", kind: e.target.value })}>
        {Object.entries(exportKinds).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </select></label>
      <label>Filter records<input key={kind + q} type="search" maxLength={160} name="q" defaultValue={q} placeholder="Search this record type" /></label>
      <div className="compact-actions">
        <button type="submit" className="secondary"><SearchOutlined /> Search</button>
        {q && <button type="button" className="quiet" onClick={() => update({ q: "", page: "" })}>Reset</button>}
      </div>
    </form>
    <div className="csv-controls">
      <div className="compact-actions">
        <strong role="status">{ids.length} selected</strong>
        <button className="quiet" disabled={!available.length || ids.length + available.length > maxCsvRecords}
          onClick={() => select([...ids, ...available])}>Select eligible on page</button>
        {!!ids.length && <button className="quiet" onClick={() => select([])}>Clear selection</button>}
      </div>
      <button className="primary" disabled={!ids.length || !data} onClick={() => update({ preview: "1" })}>Preview CSV</button>
    </div>
    <p className="csv-hint">Up to {maxCsvRecords} records and 80 distinct citations per file. Selections persist across pages and filters for this record type.</p>
    {options.isFetching && <p role="status">Checking available records…</p>}
    {options.isError && <Failure error={options.error} retry={() => void options.refetch()} />}
    {data && <>
      {hasBlocked && <aside className="repeat-notice" aria-label="Report sharing">
        <p>For a blocked record, open each listed original and enable <strong>Allow citations from this original in shared reports</strong> if it can be shared.</p>
        <button className="quiet" onClick={() => void options.refetch()}><ReloadOutlined /> Recheck access</button>
      </aside>}
      {data.total ? <>
        <p className="csv-detail">{data.total.toLocaleString()} {data.total === 1 ? "record" : "records"}{q && " matching the filter"}</p>
        <ul className="csv-options">{data.items.map(item => <Option key={item.id} id={id} kind={kind} item={item}
          checked={ids.includes(item.id)} full={ids.length >= maxCsvRecords}
          toggle={() => select(ids.includes(item.id) ? ids.filter(v => v !== item.id) : [...ids, item.id])} />)}</ul>
        <PageButtons page={data.page} size={data.page_size} total={data.total} label="Export records"
          onChange={next => update({ page: String(next) })} />
      </> : <Empty title={q ? "No matching records" : "No records of this type yet"}>Try another record type or filter.</Empty>}
    </>}
  </>;
}

export function CsvExportPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") || "entities";
  const ids = params.get("pick")?.split(",").map(Number) ?? [];
  const valid = Object.hasOwn(exportKinds, kind) && ids.length <= maxCsvRecords && new Set(ids).size === ids.length &&
    ids.every(n => Number.isSafeInteger(n) && n > 0);
  const selected = { id, kind: kind as ExportKind, ids };
  function edit() {
    const next = new URLSearchParams(params);
    next.delete("preview");
    setParams(next, { replace: true });
  }
  return <div className="reading-width csv-export">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Export CSV</h1></header>
    <AnalysisTabs id={id} view="export" />
    {!valid ? <button className="secondary" onClick={() => setParams({ view: "export" })}>Reset invalid selection</button>
      : ids.length > 0 && params.has("preview") ? <Preview {...selected} edit={edit} /> : <Picker {...selected} />}
  </div>;
}
