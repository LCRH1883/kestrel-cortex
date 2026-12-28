import { AuditLog } from "./AuditLog";
import { workspaceApp } from "./workspaceApp";
import { PageWatches } from "./PageWatches";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { ArrowRightOutlined, HistoryOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { entitiesUrl, relationshipsUrl } from "./entityData";
import { type Result, type ResultGroup, type ResultKind, resultKinds, resultUrl } from "./explorerData";
import { hypothesisUrl } from "./hypothesisData";
import { InvestigationSearch } from "./InvestigationSearch";
import { placeMapUrl } from "./placeData";
import { analysisUrl } from "./reportData";
import { reviewUrl, useLocalDay, useReviewOverview } from "./reviewData";
import { timelineUrl } from "./timelineData";
import { newWorkUrl, workKinds, workPriorities, workUrl, type WorkItem } from "./workData";
import { WorkSchedule } from "./WorkSchedule";
import "./dashboard.css";

interface Summary {
  attention: Record<string, ResultGroup>;
  counts: Record<Exclude<ResultKind, "citations" | "records">, number>;
  recent: (Result & { at: string })[];
  work: { total: number; overdue: number; due_today: number; follow_up: number; items: WorkItem[] };
}

function Metrics({ id, counts }: { id: number; counts: Summary["counts"] }) {
  const metrics = [
    ["originals", investigationUrl(id, "evidence")], ["research", investigationUrl(id, "research")],
    ["entities", entitiesUrl(id)], ["findings", analysisUrl(id, "findings")],
    ["hypotheses", hypothesisUrl(id)], ["reports", analysisUrl(id, "reports")],
  ] as const;
  return <nav className="dashboard-metrics" aria-label="Investigation totals">
    {metrics.map(([key, url]) => <RefLink to={url} key={key}>
      <strong>{counts[key].toLocaleString()}</strong><span>{resultKinds[key]}</span>
    </RefLink>)}
  </nav>;
}

function NextSteps({ id, work, today }: { id: number; work: Summary["work"]; today: string }) {
  const base = workUrl(id);
  return <section className="dashboard-work">
    <div className="section-heading">
      <h2>Tasks &amp; leads</h2>
      <div className="dashboard-actions">
        <RefLink to={newWorkUrl(id, "task")}><PlusOutlined /> New task</RefLink>
        <RefLink to={newWorkUrl(id, "lead")}><PlusOutlined /> New lead</RefLink>
      </div>
    </div>
    {work.total ? <>
      <div className="dashboard-actions dashboard-schedule">
        <RefLink to={base}>{work.total} active</RefLink>
        {work.overdue > 0 && <RefLink to={base + "&due=overdue"} className="work-overdue">{work.overdue} overdue</RefLink>}
        {work.due_today > 0 && <RefLink to={base + "&due=today"}>{work.due_today} due today</RefLink>}
        {work.follow_up > 0 && <RefLink to={base + "&due=follow_up"}>{work.follow_up} to follow up</RefLink>}
      </div>
      <ul className="dashboard-list">{work.items.map(item => <li key={item.id}>
        <div className="section-heading">
          <RefLink to={workUrl(id, item.id)}>{item.title}</RefLink>
          <span className="row-meta">{workKinds[item.kind]} · {workPriorities[item.priority]} priority</span>
        </div>
        {item.next_step && <p className="next-step">{item.next_step}</p>}
        <WorkSchedule row={item} today={today} />
      </li>)}</ul>
    </> : <p className="dashboard-hint">No active work. Add a task or follow up on a lead.</p>}
    <RefLink to={work.total ? base : base + "&status=all"}>View tasks and leads <ArrowRightOutlined /></RefLink>
  </section>;
}

function ToReview({ id }: { id: number }) {
  const overview = useReviewOverview(id);
  const base = reviewUrl(id);
  return <section className="dashboard-review">
    <div className="section-heading"><h2>Review</h2><RefLink to={base + "?view=queues"}>Review queues</RefLink></div>
    {overview.isPending && <p role="status">Checking alerts…</p>}
    {overview.isError && <Failure error={overview.error} retry={() => void overview.refetch()} />}
    {overview.isSuccess && <nav aria-label="Pending review" className="dashboard-links">
      {([
        ["New alerts", base, overview.data.counts.new],
        ["Follow-ups due", base + "?state=following", overview.data.due],
        ["Evidence flags due", base + "?view=queues&queue=flags", overview.data.flags_due],
        ["Findings due", base + "?view=queues&queue=pending", overview.data.findings_due],
      ] as const).map(([name, path, count]) => <RefLink key={name} to={path}>
        <span>{name}</span><strong className={count ? "has-count" : undefined}>{count}</strong>
      </RefLink>)}
    </nav>}
  </section>;
}

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function Activity({ id, recent }: { id: number; recent: Summary["recent"] }) {
  return <section className="dashboard-activity"><h2><HistoryOutlined /> Recent activity</h2>
    {recent.length ? <ol className="dashboard-list">
      {recent.map(item => <li key={item.kind + item.id}>
        <div>
          <RefLink to={resultUrl(id, item)}>{item.title}</RefLink>
          <div className="explorer-label">{resultKinds[item.kind]}{item.label && " · " + item.label}</div>
        </div>
        <time className="row-meta" dateTime={item.at}>{dateTime.format(new Date(item.at))}</time>
      </li>)}
    </ol> : <p className="dashboard-hint">Recent records will appear here as you work.</p>}
  </section>;
}

export function InvestigationDashboard({ investigation }: { investigation: Investigation }) {
  const { id, question, scope } = investigation;
  const today = useLocalDay();
  const summary = useQuery({
    queryKey: ["investigations", id, "dashboard", today], gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: ({ signal }) => api<Summary>(`investigations/${id}/dashboard?today=${today}`, { signal }),
  });
  return <div className="dashboard">
    {question && <p className="dashboard-question preserve">{question}</p>}
    {scope && <details className="dashboard-scope"><summary>Investigation scope</summary><p className="preserve">{scope}</p></details>}
    <AuditLog id={id} />
    <InvestigationSearch id={id} />
    {workspaceApp && <button className="secondary" onClick={() => workspaceApp?.(`export:${id}`)}>Export investigation…</button>}
    {summary.isPending && <p role="status">Opening dashboard…</p>}
    {summary.isError && <Failure error={summary.error} retry={() => void summary.refetch()} />}
    {summary.isSuccess && <>
      <Metrics id={id} counts={summary.data.counts} />
      <PageWatches id={id} />
      {Object.entries(summary.data.counts).every(([kind, total]) => kind === "work" || total === 0) &&
      <div className="dashboard-start">
        <strong>Start collecting evidence</strong>
        <RefLink to={investigationUrl(id, "evidence") + "?import=1"}>Save original file</RefLink>
        <RefLink to={investigationUrl(id, "research") + "?new=1"}>Add research note</RefLink>
      </div>}
      <div className="dashboard-columns">
        <div>
          <NextSteps id={id} today={today} work={summary.data.work} />
          <Activity id={id} recent={summary.data.recent} />
        </div>
        <div>
          <section className="dashboard-review">
            <h2>Needs attention</h2>
            {Object.entries(summary.data.attention).map(([label, group]) => <details key={label} open={group.total > 0}>
              <summary>{label} · {group.total}</summary>
              <ul className="dashboard-list">{group.items.map(row => <li key={row.id}>
                <RefLink to={resultUrl(id, row)}>{row.title}</RefLink>
              </li>)}</ul>
              {group.total > group.items.length && <p className="dashboard-hint">Showing the newest three.</p>}
            </details>)}
          </section>
          <ToReview id={id} />
          <section className="dashboard-records"><h2>Explore records</h2>
            <nav className="dashboard-links" aria-label="Other investigation records">
              <RefLink to={relationshipsUrl(id)}>Relationships <strong>{summary.data.counts.relationships}</strong></RefLink>
              <RefLink to={timelineUrl(id)}>Timeline events <strong>{summary.data.counts.timeline}</strong></RefLink>
              <RefLink to={placeMapUrl(id)}>Map places <strong>{summary.data.counts.places}</strong></RefLink>
              <RefLink to={investigationUrl(id, "evidence") + "?view=references"}>Evidence references <strong>{summary.data.counts.references}</strong></RefLink>
            </nav>
          </section>
        </div>
      </div>
    </>}
  </div>;
}
