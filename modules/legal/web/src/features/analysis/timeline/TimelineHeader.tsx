import { useEffect, type ReactNode } from "react";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { copyLinkItem, useMenuKit } from "../../claims/menuKit";
import { PresentButton } from "../AnalysisLayout";

export type TimelineView = "timeline" | "table" | "compare" | "storyline";

const VIEWS: { key: TimelineView; label: string; title?: string; count: null }[] = [
  { key: "timeline", label: "Timeline", count: null },
  { key: "table", label: "Table", title: "The same items as rows", count: null },
  { key: "compare", label: "Compare", title: "Two to four sets of events side by side on one date axis", count: null },
  { key: "storyline", label: "Storyline", title: "Follow one person, incident or pattern over time", count: null },
];

/** Set when an arrow key opened a tab on another page, so focus stays on the tabs there. */
let onTabs = false;

/** The header and the only tabs of the timeline's four views. Each page says where a tab leads from it. */
export function TimelineHeader({ view, sub, onView, action, more = [] }: {
  view: TimelineView;
  sub?: string;
  onView: (view: TimelineView) => void;
  /** The view's own button, before Prepare presentation. */
  action?: ReactNode;
  more?: ContextMenuItem[];
}) {
  const kit = useMenuKit();
  useEffect(() => {
    if (!onTabs) return;
    onTabs = false;
    requestAnimationFrame(() => document.querySelector<HTMLElement>('.page-tabs [role="tab"][aria-selected="true"]')?.focus());
  }, []);
  return (
    <>
      <PageHeader title="Timeline" sub={sub} actions={<>
        {action}
        <PresentButton />
        <MoreMenu label="More for this view" items={[
          ...more,
          copyLinkItem(kit, `${window.location.pathname}${window.location.search}`, "Copy link to this view"),
        ]} />
      </>} />
      <PageTabs>
        <ViewTabs label="Timeline views" active={view} tabs={VIEWS} onSelect={(key) => {
          if (key === view) return;
          onTabs = (key === "compare" || key === "storyline" || view === "compare" || view === "storyline")
            && document.activeElement?.getAttribute("role") === "tab";
          onView(key as TimelineView);
        }} />
      </PageTabs>
    </>
  );
}
