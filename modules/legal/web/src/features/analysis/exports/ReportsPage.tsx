import { useParams, useSearchParams } from "react-router-dom";
import { LeftPanelLead, Workspace } from "@caseorg/ui/shell/Workspace";
import "../analysis.css";
import { ExportPane } from "./ExportPane";
import { ReportForm } from "./ReportForm";
import { FORMAT_BADGE, isReportKind, REPORTS, type ReportKind } from "./reportsApi";
import { YourReports } from "./YourReports";
import "./exports.css";
import "./reports.css";

/**
 * Print & share → Reports: Word, Excel and PDF files of chosen chronology events.
 * Left: the reports with their format badges. Centre: which events (All events or a saved chronology view,
 * with the grid's counts), who it is for, options, header line and a preview of the first page; Make report.
 * Right: "Your reports" with Download, and the chosen report's details.
 * URL: /c/:code/analysis/exports?section=reports&report=events_by_issue&view=<saved view id>&sel=EX3
 */
export function ReportsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const raw = params.get("report") ?? "";
  const kind: ReportKind = isReportKind(raw) ? raw : "events_by_issue";
  const sel = params.get("sel");
  const viewId = Number(params.get("view")) || undefined;

  function update(changes: Record<string, string | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === undefined) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }

  return (
    // Reports read this case only, so the case comparison above the left panel does not apply.
    <LeftPanelLead.Provider value={null}>
    <Workspace
      id="analysis-reports"
      limits={{ left: { def: 240, max: 400 }, right: { def: 320, min: 280, max: 720 } }}
      reveal={{ right: sel || undefined }}
      left={{
        label: "Reports",
        title: "Reports",
        content: (
          <ul className="rp-kinds" aria-label="Reports">
            {REPORTS.map((r) => (
              <li key={r.value}>
                <button
                  type="button"
                  className={r.value === kind ? "rp-kind on" : "rp-kind"}
                  aria-current={r.value === kind ? "true" : undefined}
                  onClick={() => update({ report: r.value }, true)}
                >
                  <span className="rp-kind-name">{r.label}</span>
                  <span className="rp-fmts">
                    {r.formats.map((f) => (
                      <span key={f} className="file-tag">{FORMAT_BADGE[f]}</span>
                    ))}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        ),
      }}
      right={{
        label: "Your reports",
        title: "Your reports",
        content: (
          <>
            <YourReports code={code} selected={sel} onSelect={(s) => update({ sel: s.local_id })} />
            {sel && <ExportPane code={code} localId={sel} onDeleted={() => update({ sel: undefined }, true)} />}
          </>
        ),
      }}
    >
      <ReportForm key={kind} code={code} kind={kind} viewId={viewId} onMade={(s) => update({ sel: s.local_id })}
        onView={(id) => update({ view: id ? String(id) : undefined }, true)} />
    </Workspace>
    </LeftPanelLead.Provider>
  );
}
