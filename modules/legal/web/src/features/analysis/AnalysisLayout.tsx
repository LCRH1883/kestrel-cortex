import { PrinterOutlined } from "@caseorg/ui/icons";
import { createContext, useContext, useState } from "react";
import { Link, Outlet, useLocation, useParams, useSearchParams } from "react-router-dom";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { LeftPanelLead } from "@caseorg/ui/shell/Workspace";
import { CompareControl, CompareFields } from "./CompareControl";
import { CoverageNote, CoverageReportProvider, type ReportedCoverage } from "./insights/CoverageNote";
import { sharedContext } from "./selection";
import "./analysis.css";

/**
 * The analysis views no longer share a tab bar: each one is a screen of the place it is about, in the sidebar
 * (Chronology: Timeline, Map, Key events, Incidents; Claims & proof: Issue matrix, Proof map, Gaps; Home's case
 * insights; Evidence → Found in files; Drafts & binders → Print & share). See shared/ui/src/shell/navPlaces.ts.
 */

/** Views whose read-outs follow the compared cases and visibility mode (the rest show only this case). */
const COMPARING = ["overview", "map", "incidents", "timeline", "storyline", "key-events", "exports"];
/** Views about the case's events and claims, which can be turned into a presentation. */
const PRESENTABLE = ["overview", "matrix", "map", "incidents", "timeline", "storyline", "proof", "key-events", "gaps"];

/** The analysis view a path shows: /c/C1/analysis/<view>/… */
export function analysisView(pathname: string): string | undefined {
  return pathname.split("/analysis/")[1]?.split("/")[0] || undefined;
}

/** What the open screen reported about its coverage, for the header button of screens without a left panel. */
const Reported = createContext<ReportedCoverage | null>(null);

/** Print & share with the compared cases, claim and incident of the open view; undefined where it does not apply. */
export function usePresentHref(): string | undefined {
  const { code = "", localId } = useParams();
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  if (!PRESENTABLE.includes(analysisView(pathname) ?? "")) return undefined;
  const ctx = sharedContext(params);
  const present = new URLSearchParams();
  for (const c of ctx.compare ?? []) present.append("compare", c);
  if (ctx.claim) present.set("claim", ctx.claim);
  // The incident workspace keeps its incident in the path (/incidents/INC-1), not the query.
  const incident = ctx.incident ?? localId;
  if (incident) present.set("incident", incident);
  return `/c/${code}/analysis/exports${present.size ? `?${present}` : ""}`;
}

/** "Prepare presentation" in the page header, a real link. */
export function PresentButton() {
  const href = usePresentHref();
  if (!href) return null;
  return (
    <Link className="an-present" to={href} title="Print, PDF and offline exports of this view">
      <PrinterOutlined aria-hidden /> Prepare presentation
    </Link>
  );
}

/** "Coverage incomplete" in the page header, when the screen reported it. */
export function CoverageButton() {
  return <CoverageNote report={useContext(Reported)} />;
}

/** "Compare with other cases" in a screen's Display menu (?compare=&mode=). */
export function CompareCases() {
  const { code = "" } = useParams();
  return <CompareFields code={code} />;
}

/**
 * "This view" at the top of the left panel of the views that keep one, only with what applies to it: "Coverage
 * incomplete", the case comparison and Prepare presentation. Views without a left panel put the same three in their
 * header (PresentButton, CoverageButton) and Display menu (CompareCases).
 */
export function AnalysisTools({ coverage }: { coverage?: ReportedCoverage | null }) {
  const { code = "" } = useParams();
  const { pathname } = useLocation();
  const present = usePresentHref();
  const comparing = COMPARING.includes(analysisView(pathname) ?? "");
  if (!coverage && !comparing && !present) return null;
  return (
    <PanelSection title="This view">
      <div className="an-tools">
        <CoverageNote report={coverage ?? null} />
        {comparing && <CompareControl code={code} enabled />}
        <PresentButton />
      </div>
    </PanelSection>
  );
}

/** Route layout for /c/:code/analysis/*: the view's own workspace. */
export function AnalysisLayout() {
  const [coverage, setCoverage] = useState<ReportedCoverage | null>(null);
  return (
    <CoverageReportProvider set={setCoverage}>
      <Reported.Provider value={coverage}>
        <LeftPanelLead.Provider value={<AnalysisTools coverage={coverage} />}>
          <div className="an-layout">
            <div className="an-layout-body">
              <Outlet />
            </div>
          </div>
        </LeftPanelLead.Provider>
      </Reported.Provider>
    </CoverageReportProvider>
  );
}
