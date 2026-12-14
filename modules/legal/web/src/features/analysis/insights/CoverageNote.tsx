import { DownOutlined, InfoCircleOutlined } from "@ant-design/icons";
import { Popover } from "antd";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, useMenuKit } from "../../claims/menuKit";
import type { Coverage } from "./types";
import "./insights.css";

/** What the current analysis screen reported about its coverage; the tab bar shows it once. */
export interface ReportedCoverage {
  coverage: Coverage;
  /** A screen-specific hook class (ke-coverage, gp-coverage) kept on the tab-bar line. */
  className?: string;
}

const CoverageReport = createContext<((c: ReportedCoverage | null) => void) | null>(null);

export function CoverageReportProvider({ set, children }: { set: (c: ReportedCoverage | null) => void; children: ReactNode }) {
  return <CoverageReport.Provider value={set}>{children}</CoverageReport.Provider>;
}

/**
 * A screen (overview, key events, gaps) hands the coverage of its read-out to the analysis tab bar, which shows
 * "Coverage incomplete" once instead of each screen repeating the line. Cleared when the screen goes away.
 */
export function useReportCoverage(coverage: Coverage | null | undefined, className?: string) {
  const set = useContext(CoverageReport);
  useEffect(() => {
    set?.(coverage ? { coverage, className } : null);
  }, [set, coverage, className]);
  useEffect(() => () => set?.(null), [set]);
}

/**
 * "Coverage incomplete" in the tab bar: the warning mark and two words, the notes that say why in a popover.
 * Nothing when coverage is complete.
 */
export function CoverageNote({ report }: { report: ReportedCoverage | null }) {
  const coverage = report?.coverage;
  const [open, setOpen] = useState(false);
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  if (!coverage || coverage.complete) return null;
  const menuProps = bind(() => [
    { key: "why", label: "Show why…", icon: <InfoCircleOutlined />, onSelect: () => setOpen(true) },
    copyItem(kit, "copy", "Copy the notes", coverage.notes.map((n) => n.message).join("\n")),
  ]);
  return (
    <span role="status" className="an-coverage-slot">
      {menu}
      <Popover
        open={open}
        onOpenChange={setOpen}
        trigger="click"
        placement="bottomRight"
        title="Coverage incomplete"
        content={
          <div className="an-coverage-pop">
            <ul>
              {coverage.notes.map((n) => (
                <li key={n.code}>{n.message}</li>
              ))}
            </ul>
            <p className="an-note">Counts on this view may change once these are processed and reviewed.</p>
          </div>
        }
      >
        <button
          type="button"
          className={`an-tabbar-tool an-coverage warn-line${report?.className ? ` ${report.className}` : ""}`}
          aria-haspopup="dialog"
          aria-label="Coverage incomplete: show why"
          {...menuProps}
        >
          <span className="dot m-warn" aria-hidden />
          <span>Coverage incomplete</span>
          <DownOutlined aria-hidden className="an-tabbar-tool-caret" />
        </button>
      </Popover>
    </span>
  );
}
