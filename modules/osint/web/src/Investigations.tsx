import { WorkspaceTools } from "./WorkspaceTools";
import { workspaceApp } from "./workspaceApp";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { BellOutlined, EditOutlined, FolderOpenOutlined, PlusOutlined, RightOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { displayDate, investigationUrl, type Investigation } from "./data";
import { InvestigationDashboard } from "./InvestigationDashboard";
import { InvestigationEditor } from "./InvestigationEditor";
import { MoveToTrash } from "./MoveToTrash";
import { AnalysisTabs } from "./SectionTabs";
import { reviewUrl, useLocalDay } from "./reviewData";

export function InvestigationList() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const today = useLocalDay();
  const alerts = useQuery({
    queryKey: ["investigations", "alerts", today], gcTime: 0, refetchInterval: 30000,
    queryFn: ({ signal }) => api<{ alerts: Record<number, number> }>("review/alerts?today=" + today, { signal }),
  });
  const list = useQuery({
    queryKey: ["investigations"],
    queryFn: async ({ signal }) => (await api<{ investigations: Investigation[] }>("investigations", { signal })).investigations,
  });
  const [filter, setFilter] = useState("all");
  const [term, setTerm] = useState("");
  const rows = list.data || [];
  const pending = (row: Investigation) => alerts.data?.alerts[row.id] || 0;
  const filtered = rows.filter(row => (filter === "all" || row.status === filter || (filter === "alerts" && pending(row))) &&
    [row.title, row.question, row.scope].some(s => s.toLowerCase().includes(term.trim().toLowerCase())));
  return <div className="reading-width">
    <header className="page-heading"><h1>Investigations</h1>
      {workspaceApp && <button onClick={() => workspaceApp?.("import")}>Import investigation…</button>}
      <button className="primary" onClick={() => setParams({ new: "1" })}><PlusOutlined /> New investigation</button>
    </header>
    {list.isPending && <p role="status">Loading investigations…</p>}
    {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
    {alerts.isError && <Failure error={alerts.error} retry={() => void alerts.refetch()} />}
    {rows.length > 0 && <WorkspaceTools rows={rows} />}
    {rows.length > 0 && <div className="compact-actions">
      <label>Find an investigation<input type="search" value={term} onChange={e => setTerm(e.target.value)} /></label>
      <label>Show<select value={filter} onChange={e => setFilter(e.target.value)}>
        <option value="all">All ({rows.length})</option>
        <option value="open">Open ({rows.filter(r => r.status === "open").length})</option>
        <option value="closed">Closed ({rows.filter(r => r.status === "closed").length})</option>
        <option value="alerts">With review alerts ({rows.filter(pending).length})</option>
      </select></label>
      {!filtered.length && <span role="status">No matches</span>}
    </div>}
    {list.data && (list.data.length ? <ul className="index-list investigation-index">
      {filtered.map((record) => <li key={record.id}><RefLink to={investigationUrl(record.id)}>
        <FolderOpenOutlined /><span className="row-main"><strong>{record.title}</strong>
        {record.question && <span>{record.question}</span>}</span>
        <span className="row-meta">{record.status === "open" ? "Open" : "Closed"}</span><RightOutlined />
      </RefLink>
        {alerts.isSuccess && !!alerts.data.alerts[record.id] && <RefLink className="investigation-alerts" to={reviewUrl(record.id)}>
          <BellOutlined />{alerts.data.alerts[record.id]} {alerts.data.alerts[record.id] === 1 ? "alert" : "alerts"}</RefLink>}
      </li>)}
    </ul> : <Empty title="No investigations yet">Create an investigation to start a research log and evidence register.</Empty>)}
    {params.has("new") && <InvestigationEditor close={() => setParams({}, { replace: true })}
      onSaved={(record) => navigate(investigationUrl(record.id), { replace: true })} />}
  </div>;
}

export function InvestigationOverview({ record }: { record: Investigation }) {
  const [params, setParams] = useSearchParams();
  const clear = () => setParams({}, { replace: true });
  return <div className="reading-width">
    <header className="page-heading"><h1>{record.title}</h1><div className="compact-actions">
      <button className="secondary" onClick={() => setParams({ edit: "1" })}><EditOutlined /> Edit investigation</button>
      <MoveToTrash id={record.id} title={record.title} /></div></header>
    <p className="metadata">{record.status === "open" ? "Open" : "Closed"} · Created {displayDate(record.created_at)}</p>
    <AnalysisTabs id={record.id} view="overview" />
    <InvestigationDashboard investigation={record} />
    {params.has("edit") && <InvestigationEditor original={record} close={clear} onSaved={clear} />}
  </div>;
}
