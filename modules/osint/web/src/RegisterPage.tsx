import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/http";
import { CloseOutlined, EditOutlined, ExportOutlined, PlusOutlined, RightOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useEffect, type FormEvent } from "react";
import { Dialog, Empty, Failure, FormActions } from "./controls";
import { EvidenceTabs } from "./SectionTabs";
import { JournalEditor } from "./JournalEditor";
import { JournalEntry, JournalPreview, journalRow } from "./JournalEntry";
import {
  displayDate, getRegister, investigationUrl, journalOutcomes, loadResearchEntry, registerKey, safeWebUrl,
  submit, type Investigation, type Register, type SourceRecord,
} from "./data";

const wording = {
  research: {
    heading: "Research journal", item: "entry", add: "Add entry", edit: "Edit entry",
    empty: "No research entries yet", lead: "Record what you checked, what you found and what to investigate next.",
    noteLabel: "Research notes",
  },
  evidence: {
    heading: "Evidence", item: "reference", add: "Add reference", edit: "Edit reference",
    empty: "No evidence references yet", lead: "Record a pointer to a source. Open a reference to attach an original file.",
    noteLabel: "Source notes",
  },
} as const;

function RecordEditor({ id, register, entry, close, saved }: {
  id: number; register: Register; entry?: SourceRecord; close: () => void; saved: (record: SourceRecord) => void;
}) {
  const words = wording[register];
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: (values: Record<string, FormDataEntryValue>) => {
      if (values.url && !safeWebUrl(String(values.url))) throw new Error("Enter a full HTTP or HTTPS address.");
      const path = `investigations/${id}/${register}`;
      return entry ? submit<SourceRecord>(`${path}/${entry.id}`, "PATCH", values) : submit<SourceRecord>(path, "POST", values);
    },
    onSuccess: (record) => {
      client.setQueryData<SourceRecord[]>(registerKey(id, register), (old = []) =>
        entry ? old.map((row) => row.id === record.id ? record : row) : [record, ...old]);
      void client.invalidateQueries({ queryKey: registerKey(id, register) });
      saved(record);
    },
  });
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate(Object.fromEntries(new FormData(event.currentTarget)));
  }
  return <Dialog title={entry ? words.edit : words.add} busy={mutation.isPending} close={close}>
    <form onSubmit={handleSubmit}>
      <label>Title<input name="title" maxLength={240} defaultValue={entry?.title} autoFocus required /></label>
      <label>Source URL<input type="url" name="url" maxLength={2048} defaultValue={entry?.url} placeholder="https://" /></label>
      <label>{words.noteLabel}<textarea name="notes" defaultValue={entry?.notes} rows={5} /></label>
      {mutation.isError && <Failure error={mutation.error} />}
      <FormActions busy={mutation.isPending} close={close} action={entry ? "Save changes" : words.add} />
    </form>
  </Dialog>;
}

export function RegisterPage({ investigation, register }: { investigation: Investigation; register: Register }) {
  const id = investigation.id;
  const words = wording[register];
  const journal = register === "research";
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const records = useQuery({
    queryKey: registerKey(id, register),
    queryFn: ({ signal }) => getRegister(id, register, signal),
    ...(journal ? { gcTime: 0, refetchOnWindowFocus: "always" as const } : {}),
  });
  const selected = params.get("item");
  const selectedRow = selected && records.isSuccess ? records.data.find(r => String(r.id) === selected) : undefined;
  const detail = useQuery({
    queryKey: [...registerKey(id, "research"), "entry", selected],
    queryFn: ({ signal }) => loadResearchEntry(id, Number(selected), signal),
    enabled: journal && !!selectedRow, gcTime: 0, refetchOnWindowFocus: "always",
  });
  useEffect(() => {
    if (journal && detail.error instanceof ApiError && detail.error.status === 404) {
      void client.invalidateQueries({ queryKey: registerKey(id, "research"), exact: true });
    }
  }, [client, detail.error, id, journal]);
  const research = journal && selectedRow && detail.isSuccess ? detail.data : undefined;
  const entry = journal ? research : selectedRow;
  const checking = journal && (records.isFetching || detail.isFetching);
  const edit = params.get("edit");
  const outcome = journal ? params.get("outcome") : null;
  const filter = outcome && Object.hasOwn(journalOutcomes, outcome) ? outcome : "";
  const showForm = (next: Record<string, string>) => setParams(filter ? { outcome: filter, ...next } : next);
  const rows = records.isSuccess && (!journal || !records.isFetching) ?
    records.data.filter(row => !filter || (journalRow(row) && row.outcome === filter)) : undefined;
  const go = (record?: SourceRecord) => {
    const next = new URLSearchParams();
    if (!journal) next.set("view", "references");
    if (filter && (!record || (journalRow(record) && record.outcome === filter))) next.set("outcome", filter);
    if (record) next.set("item", String(record.id));
    setParams(next, { replace: true });
  };
  const remove = useMutation({
    mutationFn: (row: SourceRecord) => {
      const revision = journalRow(row) ? `?revision=${row.revision}` : "";
      return api<void>(`investigations/${id}/${register}/${row.id}${revision}`, { method: "DELETE" });
    },
    onSuccess: (_, deleted) => {
      client.setQueryData<SourceRecord[]>(registerKey(id, register), (old = []) => old.filter(r => r.id !== deleted.id));
      if (journal) void client.invalidateQueries({ queryKey: ["investigations", id], refetchType: "none" });
      void client.invalidateQueries({ queryKey: registerKey(id, register), exact: true });
      go();
    },
    onError: error => {
      if (journal && error instanceof ApiError && [404, 409].includes(error.status)) {
        void client.invalidateQueries({ queryKey: registerKey(id, "research") });
      }
    },
  });
  const url = entry?.url && safeWebUrl(entry.url);
  const inspector = entry && !checking ? {
    title: journal ? "Research entry" : "Evidence reference",
    extra: <button className="icon-button" aria-label="Close details" onClick={() => go()}><CloseOutlined /></button>,
    content: <div className="record-detail">
      <h2>{entry.title}</h2>
      <p className="metadata">Added {displayDate(entry.created_at)}</p>
      {url && <a href={url} target="_blank" rel="noreferrer">{entry.url} <ExportOutlined /></a>}
      {research ? <JournalEntry id={id} entry={research} /> :
        <><h3>{words.noteLabel}</h3><p className="preserve">{entry.notes || "No notes recorded."}</p></>}
      <div className="detail-actions">
        {!journal && <RefLink className="button-link" to={`?import=1&reference=${entry.id}`}>Save original file</RefLink>}
        <button className="secondary" onClick={() => showForm({ item: String(entry.id), edit: "1" })}><EditOutlined /> Edit</button>
        <button className="quiet" onClick={() => showForm({ item: String(entry.id), remove: "1" })}>Remove {words.item}</button>
      </div>
    </div>,
  } : undefined;
  return <>
    <Workspace id={`osint-${register}`} right={inspector} reveal={{ right: entry?.id }}>
      <div className={journal ? "reading-width journal-page" : "reading-width"}>
        <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
        <header className="page-heading"><h1>{words.heading}</h1>
          <button className="primary" onClick={() => showForm({ new: "1" })}><PlusOutlined /> {words.add}</button>
        </header>
        {!journal && <EvidenceTabs id={id} refs />}
        {journal && records.isSuccess && !!records.data.length && <label className="journal-filter">Filter by outcome
          <select value={filter} onChange={event => setParams(event.target.value ? { outcome: event.target.value } : {})}>
            <option value="">All outcomes</option>
            {Object.entries(journalOutcomes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>}
        {(records.isPending || (journal && records.isFetching)) && <p role="status">Loading {words.heading.toLowerCase()}…</p>}
        {records.isError && <Failure error={records.error} retry={() => void records.refetch()} />}
        {selected && rows && !selectedRow && <p role="status">This {words.item} is unavailable.</p>}
        {journal && selectedRow && detail.isFetching && <p role="status">Checking original evidence…</p>}
        {journal && selectedRow && detail.isError && <Failure error={detail.error} retry={() => void detail.refetch()} />}
        {rows && (rows.length ? <ul aria-label={words.heading} className="index-list">
          {rows.map(row => <li key={row.id}><RefLink className={row.id === entry?.id ? "is-current" : undefined}
            to={`?item=${row.id}` + (filter ? `&outcome=${filter}` : "")}>
            <span className="row-main"><strong>{row.title}</strong>
              {journalRow(row) ? <JournalPreview row={row} /> : row.url && <span>{row.url}</span>}
            </span><span className="row-meta">{displayDate(row.created_at)}</span><RightOutlined /></RefLink></li>)}
        </ul> : filter ? <Empty title="No entries with this outcome"><RefLink to={investigationUrl(id, "research")}>
          Show all entries</RefLink></Empty> : <Empty title={words.empty}>{words.lead}</Empty>)}
      </div>
    </Workspace>
    {(params.has("new") || (edit && entry)) && (journal ?
      <JournalEditor key={research?.id ?? "new"} id={id} entry={edit ? research : undefined}
        original={Number(params.get("original"))} anchor={Number(params.get("anchor"))}
        checking={!!edit && checking} close={() => go(entry)} saved={go} /> :
      <RecordEditor id={id} register={register} entry={edit ? entry : undefined} close={() => go(entry)} saved={go} />)}
    {params.has("remove") && entry && !checking && <Dialog title={`Remove this ${words.item}?`}
      close={() => go(entry)} busy={remove.isPending}>
      <p>{entry.title}</p>
      {journal && <p>Original files, saved citations and linked tasks or leads will remain. The link to this entry will be removed.</p>}
      {remove.isError && <Failure error={remove.error} />}
      <footer className="form-actions"><button className="secondary" onClick={() => go(entry)} disabled={remove.isPending}>Cancel</button>
        <button className="danger" disabled={remove.isPending} onClick={() => remove.mutate(entry)}>Remove {words.item}</button></footer>
    </Dialog>}
  </>;
}
