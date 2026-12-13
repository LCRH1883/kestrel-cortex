import { PrinterOutlined } from "@ant-design/icons";
import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useParams, useSearchParams } from "react-router-dom";
import { CompareControl } from "./CompareControl";
import { CoverageNote, CoverageReportProvider, type ReportedCoverage } from "./insights/CoverageNote";
import { analysisHref, sharedContext } from "./selection";
import "./analysis.css";

export type AnalysisTab =
  | "overview"
  | "matrix"
  | "map"
  | "incidents"
  | "timeline"
  | "proof"
  | "key-events"
  | "gaps"
  | "documents" | "suggestions";

const TABS: { value: AnalysisTab; label: string }[] = [
  { value: "overview", label: "Overview" },
  { value: "matrix", label: "Matrix" },
  { value: "map", label: "Map" },
  { value: "incidents", label: "Incidents" },
  { value: "timeline", label: "Timeline" },
  { value: "proof", label: "Proof" },
  { value: "key-events", label: "Key events" },
  { value: "gaps", label: "Gaps" },
  { value: "documents", label: "Documents" },
  { value: "suggestions", label: "Suggestions" },
];

/** Views whose read-outs follow the compared cases and visibility mode (the rest show only this case). */
const COMPARING: (AnalysisTab | "exports")[] = ["overview", "map", "incidents", "timeline", "key-events", "exports"];

/** Which tab a path belongs to. The storyline is a mode of the timeline; exports has no tab (its button is current). */
function tabFor(pathname: string): AnalysisTab | "exports" | undefined {
  const seg = pathname.split("/analysis/")[1]?.split("/")[0];
  if (seg === "storyline") return "timeline";
  if (seg === "exports") return "exports";
  return TABS.find((t) => t.value === seg)?.value;
}

/**
 * The one analysis tab bar: full width under the top bar, the same on every analysis screen, so all views fit
 * without scrolling and nothing moves between pages. Each tab is a real link
 * that keeps the shared context (compared cases, visibility, selected event, incident); see ./selection.ts.
 * Right of the tabs, once for every view: "Coverage incomplete" (when the screen reports it) and the case
 * comparison ("Compare: Only this case ▾"), then Prepare presentation.
 */
export function AnalysisTabBar({ coverage }: { coverage?: ReportedCoverage | null }) {
  const { code = "", localId } = useParams();
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const current = tabFor(pathname);
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    const reveal = () => nav.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
    reveal();
    window.addEventListener("resize", reveal);
    return () => window.removeEventListener("resize", reveal);
  }, [current]);
  const ctx = sharedContext(params);
  // The incident workspace keeps its incident in the path (/incidents/INC-1), not the query.
  const withIncident = localId && !ctx.incident ? { ...ctx, incident: localId } : ctx;
  const present = new URLSearchParams();
  for (const c of ctx.compare ?? []) present.append("compare", c);
  if (ctx.claim) present.set("claim", ctx.claim);
  const incident = ctx.incident ?? localId;
  if (incident) present.set("incident", incident);
  const onExports = current === "exports";
  return (
    <nav ref={nav} className="an-tabbar" aria-label="Analysis views">
      <span className="an-tabbar-label" aria-hidden>
        Analysis
      </span>
      <div className="an-tabbar-tabs">
        {TABS.map((t) => (
          <Link
            key={t.value}
            className="an-tab"
            to={analysisHref(code, t.value, withIncident)}
            aria-current={current === t.value ? "page" : undefined}
          >
            {t.label}
          </Link>
        ))}
      </div>
      <div className="an-tabbar-tools">
        <CoverageNote report={coverage ?? null} />
        <CompareControl code={code} enabled={!!current && COMPARING.includes(current)} />
      </div>
      <Link
        className="an-tabbar-present"
        to={`/c/${code}/analysis/exports${present.size ? `?${present}` : ""}`}
        aria-current={onExports ? "page" : undefined}
        title="Print, PDF and offline exports"
      >
        <PrinterOutlined aria-hidden /> Prepare presentation
      </Link>
    </nav>
  );
}

/** Route layout for /c/:code/analysis/*: the tab bar, then the screen's own three-panel workspace below it. */
export function AnalysisLayout() {
  const [coverage, setCoverage] = useState<ReportedCoverage | null>(null);
  return (
    <CoverageReportProvider set={setCoverage}>
      <div className="an-layout">
        <AnalysisTabBar coverage={coverage} />
        <div className="an-layout-body">
          <Outlet />
        </div>
      </div>
    </CoverageReportProvider>
  );
}
