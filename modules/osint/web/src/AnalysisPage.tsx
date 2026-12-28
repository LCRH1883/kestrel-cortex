import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { originalUrl } from "./evidenceData";
import { FindingEditor } from "./FindingEditor";
import { FrozenReport, ReportsPage } from "./ReportsPage";
import { analysisUrl, citationLabel, findingsKey, type Finding } from "./reportData";
import { newHypothesisUrl } from "./hypothesisData";
import { AnalysisTabs } from "./SectionTabs";
import { RepeatedCitations } from "./RepeatedCitations";
import { reliabilityLabels } from "./sourceReviewData";

export function AnalysisPage({ investigation, view }: { investigation: Investigation; view: "findings" | "reports" }) {
  const id = investigation.id;
  const [params, setParams] = useSearchParams();
  const frozen = view === "reports" && params.has("revision");
  const focus = view === "findings" ? params.get("finding") : null;
  const cited = new Set(focus ? params.get("citations")?.split(",").map(Number) : []);
  const target: Record<string, string> = focus === null ? { view } : { view, finding: focus };
  if (focus && params.has("citations")) target.citations = params.get("citations") || "";
  const close = () => setParams(target, { replace: true });
  const rows = useQuery({ queryKey: findingsKey(id), enabled: !frozen, queryFn: async ({ signal }) =>
    (await api<{ findings: Finding[] }>(`investigations/${id}/findings`, { signal })).findings });
  const item = rows.data?.find((r) => r.id === Number(params.get("edit")));
  const visible = focus === null ? rows.data : rows.data?.filter(r => r.id === Number(focus));
  return <div className="reading-width">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>{view === "reports" ? "Reports" : "Findings"}</h1>
      {view === "findings" && <button className="primary" onClick={() => setParams({ view, new: "1" })}>New finding</button>}
    </header>
    <AnalysisTabs id={id} view={view} />
    {frozen && <FrozenReport id={id} revision={Number(params.get("revision"))} sources={params.get("sources")} />}
    {focus !== null && <p><RefLink to={analysisUrl(id, "findings")}>All findings</RefLink></p>}
    {!frozen && rows.isPending && <p role="status">Loading findings…</p>}
    {!frozen && rows.isError && <Failure error={rows.error} retry={() => void rows.refetch()} />}
    {!frozen && rows.isSuccess && (view === "reports" ? <ReportsPage key={id} investigation={investigation} findings={rows.data} />
      : visible?.length ? <ul className="findings-list">{visible.map((f) => <li key={f.id}>
        <div className="section-heading"><h2>{f.title}</h2><button className="quiet" onClick={() => setParams({ ...target, edit: String(f.id) })}>Edit finding</button></div>
        <p className="preserve">{f.body}</p>
        {f.confidence !== "unassessed" && <p className="metadata">Confidence · {f.confidence}</p>}
        {f.rationale && <p className="preserve">{f.rationale}</p>}
        {f.review_date && <p>Review date · <time dateTime={f.review_date}>{f.review_date}</time></p>}
        <ul className="citation-list">{f.citations.map((c) => <li key={c.anchor_id}
          className={cited.has(c.anchor_id) ? "selected-citation" : undefined}>
          <span className="role-word">{citationLabel(c)}</span> <RefLink to={originalUrl(id, c.original_id, c.anchor_id)}>{c.filename} · {c.locator}</RefLink>
          <span className="match-reasons">Source reliability · {reliabilityLabels[c.reliability]}</span>
        </li>)}</ul>
        <RepeatedCitations id={id} repeats={f.repeats} files={f.citations} />
        <RefLink to={newHypothesisUrl(id, f.id)}>Start a hypothesis from this finding</RefLink>
      </li>)}</ul> : focus !== null ? <Empty title="Finding unavailable" />
        : <Empty title="No findings yet">Record a conclusion and link it to its supporting or conflicting evidence.</Empty>)}
    {view === "findings" && (params.has("new") || item) && <FindingEditor key={item?.id ?? "new"} id={id} finding={item}
      seed={params.has("anchor") ? { original: Number(params.get("original")), anchor: Number(params.get("anchor")) } : undefined} close={close} />}
  </div>;
}
