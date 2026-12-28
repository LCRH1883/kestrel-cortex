import { RefLink } from "@caseorg/ui/links/RefLink";
import { investigationUrl } from "./data";
import { entitiesUrl, relationshipsUrl } from "./entityData";
import { datasetsUrl } from "./importData";
import { analysisUrl } from "./reportData";
import { graphUrl } from "./relationshipGraphData";
import { timelineUrl } from "./timelineData";
import { placeMapUrl } from "./placeData";
import { workUrl } from "./workData";
import { hypothesisUrl } from "./hypothesisData";
import { exportUrl } from "./exportData";
import { directoryUrl } from "./directoryData";
import { comparisonUrl } from "./fileComparisonData";

export function AnalysisTabs({ id, view }: { id: number; view: "overview" | "reports" | "findings" | "entities" | "relationships" | "graph" | "timeline" | "map" | "work" | "hypotheses" | "export" }) {
  const type = view === "entities" ? "entities" : view === "relationships" || view === "graph" ? "relationships" :
    view === "timeline" ? "events" : view === "map" ? "places" : undefined;
  return <nav className="section-tabs" aria-label="Investigation views">
    <RefLink className={view === "overview" ? "current" : undefined} to={investigationUrl(id)}>Overview</RefLink>
    <RefLink className={view === "work" ? "current" : undefined} to={workUrl(id)}>Tasks &amp; leads</RefLink>
    <RefLink className={view === "entities" ? "current" : undefined} to={entitiesUrl(id)}>Entities</RefLink>
    <RefLink className={view === "relationships" ? "current" : undefined} to={relationshipsUrl(id)}>Relationships</RefLink>
    <RefLink className={view === "graph" ? "current" : undefined} to={graphUrl(id)}>Graph</RefLink>
    <RefLink className={view === "timeline" ? "current" : undefined} to={timelineUrl(id)}>Timeline</RefLink>
    <RefLink className={view === "map" ? "current" : undefined} to={placeMapUrl(id)}>Map</RefLink>
    <RefLink className={view === "findings" ? "current" : undefined} to={analysisUrl(id, "findings")}>Findings</RefLink>
    <RefLink className={view === "hypotheses" ? "current" : undefined} to={hypothesisUrl(id)}>Hypotheses</RefLink>
    <RefLink className={view === "reports" ? "current" : undefined} to={analysisUrl(id, "reports")}>Reports</RefLink>
    <RefLink className={view === "export" ? "current" : undefined} to={exportUrl(id, type)}>Export CSV</RefLink>
  </nav>;
}

export function EvidenceTabs({ id, refs, datasets, sources, comparison }: {
  id: number; refs?: boolean; datasets?: boolean; sources?: boolean; comparison?: boolean;
}) {
  return <nav className="section-tabs" aria-label="Evidence views">
    <RefLink className={refs || datasets || sources || comparison ? undefined : "current"} to={investigationUrl(id, "evidence")}>Original files</RefLink>
    <RefLink className={sources ? "current" : undefined} to={directoryUrl(id)}>Source directory</RefLink>
    <RefLink className={datasets ? "current" : undefined} to={datasetsUrl(id)}>Public records</RefLink>
    <RefLink className={refs ? "current" : undefined} to={`${investigationUrl(id, "evidence")}?view=references`}>References</RefLink>
    <RefLink className={comparison ? "current" : undefined} to={comparisonUrl(id)}>Compare files</RefLink>
  </nav>;
}
