import { useMemo, useState, type ReactNode } from "react";
import { Into, PageSlots } from "./pageSlots";
export { PagePanels } from "./pageSlots";
import { useLocation } from "react-router-dom";
import { HistoryNav } from "./HistoryNav";
import { activeNav } from "./navPlaces";
import "./pageHeader.css";

/**
 * The one header row of every page: Back and Forward, the title, one grey line, the page's buttons, and the buttons that
 * show or hide the side panels. The frame draws the row (`PageFrame`); a screen fills it with `<PageHeader>`, and a row
 * of tabs across the whole page with `<PageTabs>`. A screen that sets no header shows its name from the sidebar.
 */
export function PageFrame({ children }: { children: ReactNode }) {
  const [title, setTitle] = useState<HTMLElement | null>(null);
  const [actions, setActions] = useState<HTMLElement | null>(null);
  const [panels, setPanels] = useState<HTMLElement | null>(null);
  const [tabs, setTabs] = useState<HTMLElement | null>(null);
  const slots = useMemo(() => ({ title, actions, panels, tabs }), [title, actions, panels, tabs]);
  const here = activeNav(useLocation().pathname);
  return (
    <PageSlots.Provider value={slots}>
      <div className="page">
        <header className="page-head">
          <HistoryNav />
          <div className="page-title" ref={setTitle} />
          {/* Shown by the stylesheet only while the screen has set no title of its own. */}
          {here && <div className="page-title-default"><h1>{here.sub.label}</h1></div>}
          <div className="page-actions" ref={setActions} />
          <div className="page-panels" ref={setPanels} />
        </header>
        <div className="page-tabs" ref={setTabs} />
        <main className="app-main">{children}</main>
      </div>
    </PageSlots.Provider>
  );
}

/** Outside a page (an item in a window of its own): only the buttons of its `PageHeader` are drawn, into `actions`. */
export function HeaderActionsInto({ actions, children }: { actions: HTMLElement | null; children: ReactNode }) {
  const slots = useMemo(() => ({ title: null, actions, panels: null, tabs: null }), [actions]);
  return <PageSlots.Provider value={slots}>{children}</PageSlots.Provider>;
}

/** Draw into one of the header's places; nothing while there is no frame around the screen. */
export function PageHeader({ title, name, lead, sub, actions }: {
  title: ReactNode;
  /** Full title on hover, when `title` can be cut off. */
  name?: string;
  /** Before the title, e.g. the item's label as a link. */
  lead?: ReactNode;
  /** One grey line beside the title: a count, a court file number. */
  sub?: ReactNode;
  /** At most two buttons, one of them blue; the rest go under ⋯. */
  actions?: ReactNode;
}) {
  return (
    <>
      <Into slot="title">
        {lead && <span className="page-lead">{lead}</span>}
        <h1 title={name ?? (typeof title === "string" ? title : undefined)}>{title}</h1>
        {sub && <span className="page-sub">{sub}</span>}
      </Into>
      <Into slot="actions">{actions}</Into>
    </>
  );
}

/** A row of tabs under the header, above the page and its details panel. One row per screen at most. */
export function PageTabs({ children }: { children: ReactNode }) {
  return <Into slot="tabs">{children}</Into>;
}
