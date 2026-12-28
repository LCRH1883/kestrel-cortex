import type { FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { PlusOutlined, RightOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { PageButtons } from "./PageButtons";
import { useLocalDay } from "./reviewData";
import { AnalysisTabs } from "./SectionTabs";
import {
  isClosed, workFilters, workKey, workKinds, workPath, workPriorities, workStatuses, workUrl, type WorkList,
} from "./workData";
import { JournalWork, WorkEditor } from "./WorkEditor";
import { WorkInspector } from "./WorkInspector";
import { WorkSchedule } from "./WorkSchedule";
import "./WorkPage.css";

function listUrl(id: number, filters: URLSearchParams) {
  return workUrl(id) + (filters.toString() ? "&" + filters : "");
}

function WorkFilters({ id, filters }: { id: number; filters: URLSearchParams }) {
  const navigate = useNavigate();
  const status = filters.get("status") ?? "active";
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams(filters);
    const fields = new FormData(event.currentTarget);
    next.delete("page");
    for (const key of ["q", "kind", "priority", "status", "due"]) {
      const value = String(fields.get(key) ?? "").trim();
      if (value && !(key === "status" && value === "active")) next.set(key, value);
      else next.delete(key);
    }
    if (isClosed(next.get("status") ?? "")) next.delete("due");
    navigate(listUrl(id, next));
  }
  return <form className="work-filters" onSubmit={apply} role="search" aria-label="Filter tasks and leads"
    onChange={event => { if (event.target instanceof HTMLSelectElement) event.currentTarget.requestSubmit(); }}>
    <label className="work-search">Search tasks and leads
      <input type="search" name="q" placeholder="Title, notes or next step" defaultValue={filters.get("q") ?? ""} maxLength={160} />
    </label>
    <label>Type<select name="kind" defaultValue={filters.get("kind") ?? ""}>
      <option value="">Both types</option><option value="task">Tasks</option><option value="lead">Leads</option>
    </select></label>
    <label>Status<select name="status" defaultValue={status}>
      <option value="active">Active</option><option value="closed">Closed</option><option value="all">All statuses</option>
      {Object.entries(workStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    <label>Priority<select name="priority" defaultValue={filters.get("priority") ?? ""}>
      <option value="">Any priority</option>
      {Object.entries(workPriorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    <label>Schedule<select name="due" disabled={isClosed(status)} defaultValue={filters.get("due") ?? ""}>
      <option value="">Any date</option><option value="overdue">Overdue</option><option value="today">Due today</option>
      <option value="upcoming">Due later</option><option value="follow_up">Follow-up due</option>
      <option value="unscheduled">Unscheduled</option>
    </select></label>
    <div className="compact-actions">
      <button type="submit" className="secondary"><SearchOutlined /> Search</button>
      {filters.toString() && <button type="button" className="quiet" onClick={() => navigate(workUrl(id))}>Reset</button>}
    </div>
  </form>;
}

function WorkResults({ id, filters, today }: { id: number; filters: URLSearchParams; today: string }) {
  const navigate = useNavigate();
  const query = new URLSearchParams(filters);
  query.set("today", today);
  if (!query.has("status")) query.set("status", "active");
  const list = useQuery({
    queryKey: [...workKey(id), "list", query.toString()], gcTime: 0,
    queryFn: ({ signal }) => api<WorkList>(workPath(id) + "?" + query, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  const data = list.isSuccess && !list.isFetching ? list.data : undefined;
  function changePage(page: number) {
    const next = new URLSearchParams(filters);
    next.set("page", String(page));
    navigate(listUrl(id, next));
  }
  return <>
    <WorkFilters key={filters.toString()} id={id} filters={filters} />
    {filters.has("research_id") && <p className="metadata">Showing work linked to{" "}
      <RefLink to={investigationUrl(id, "research") + "?item=" + Number(filters.get("research_id"))}>this journal entry</RefLink>.
    </p>}
    {(filters.has("original_id") || filters.has("anchor_id")) && <p className="metadata">
      Showing items linked to {filters.has("anchor_id") ? "citation #" + filters.get("anchor_id") : "original #" + filters.get("original_id")}.
    </p>}
    {list.isError ? <Failure error={list.error} retry={() => void list.refetch()} />
      : !data ? <p role="status">Opening tasks and leads…</p>
      : !data.items.length ? filters.toString()
        ? <Empty title="No matching items">Try changing the filters or <RefLink to={workUrl(id)}>return to active items</RefLink>.</Empty>
        : <Empty title="No active tasks or leads">Add a task to track work or a lead to investigate. Choose Closed to review earlier work.</Empty>
      : <>
        <div className="work-counts">
          <span role="status">{data.total} {data.total === 1 ? "item" : "items"}</span>
          <PageButtons page={data.page} total={data.total} size={data.page_size} onChange={changePage} />
        </div>
        <ul className="index-list work-list">
          {data.items.map(row => <li key={row.id}>
            <RefLink to={listUrl(id, filters) + "&item=" + row.id}>
              <span className="row-main">
                <span className="work-meta">{workKinds[row.kind]} · {workStatuses[row.status]} · {
                  row.priority === "high" ? <b>High priority</b> : workPriorities[row.priority] + " priority"
                }{row.citation_count > 0 && ` · ${row.citation_count} ${row.citation_count === 1 ? "citation" : "citations"}`}</span>
                <strong>{row.title}</strong>
                {row.next_step && <span>{row.next_step}</span>}
              </span>
              <WorkSchedule row={row} today={today} />
              <RightOutlined />
            </RefLink>
          </li>)}
        </ul>
      </>}
  </>;
}

export function WorkPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const today = useLocalDay();
  const filters = workFilters(params);
  const index = listUrl(id, filters);
  function positive(key: string) {
    const raw = params.get(key);
    return raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : undefined;
  }
  const selected = positive("item");
  const original = positive("original"), anchor = positive("anchor");
  const research = positive("research");
  const invalidSource = (params.has("original") && !original) || (params.has("anchor") && (!anchor || !original))
    || (params.has("research") && (!research || !!original));
  const kind = params.get("new");
  const close = () => navigate(research ? investigationUrl(id, "research") + "?item=" + research : index, { replace: true });
  return <section className="reading-width work-page" aria-label="Investigation tasks and leads">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading">
      <h1>Tasks &amp; leads</h1>
      {!params.has("item") && <div className="compact-actions">
        <button className="secondary" onClick={() => navigate(index + "&new=lead")}>New lead</button>
        <button className="primary" onClick={() => navigate(index + "&new=task")}><PlusOutlined /> New task</button>
      </div>}
    </header>
    <AnalysisTabs id={id} view="work" />
    {selected ? <WorkInspector key={selected} id={id} item={selected} back={index} today={today} />
      : params.has("item") ? <Empty title="Invalid item link"><RefLink to={index}>Return to tasks and leads</RefLink></Empty>
      : <WorkResults id={id} filters={filters} today={today} />}
    {!params.has("item") && params.has("new") && (invalidSource || (kind !== "lead" && kind !== "task")
      ? <Dialog title="Invalid link" busy={false} close={close}>
          <p role="alert">Open the original evidence or create a task or lead from this investigation.</p>
        </Dialog>
      : research ? <JournalWork key={params.toString()} id={id} kind={kind} research={research} close={close}
          saved={row => navigate(index + "&item=" + row.id, { replace: true })} />
      : <WorkEditor key={params.toString()} id={id} kind={kind} original={original} anchor={anchor} close={close}
          saved={row => navigate(index + "&item=" + row.id, { replace: true })} />)}
  </section>;
}
