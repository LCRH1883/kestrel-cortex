/**
 * ViewTabs: the row of view tabs at the top of a list screen, each with a count pill.
 *
 * Adoption (list screens):
 *   <ViewTabs label="Evidence views" active={activeKey} onSelect={openView}
 *     tabs={[{ key: "all", label: "All events", count: 212 },
 *            ...savedViews.map((v) => ({ key: String(v.id), label: v.name, count: counts[v.id], starred: v.starred,
 *                                        editable: true }))]}
 *     onSaveView={() => askName()}                   // optional: shows "+ Save view" after the tabs
 *     onRename={(key) => …} onStar={(key) => …} onDelete={(key) => …}   // optional: "⋯" on the active editable tab
 *     trailing={<a href="…">Importance</a>} />       // optional: right-hand links
 *
 * - `active` is the key of the open tab, or null when none applies (e.g. filters changed away from every view).
 * - At most six tabs show in a row; with more, five and a "More" menu (splitTabs).
 * - Starred tabs move to the front (orderTabs). Pass the tabs in the screen's own order otherwise.
 * - The active tab is marked by an underline AND bold text, not colour alone. A starred tab shows ★ before its name.
 * - Keyboard: the tabs are one stop (role=tablist); Left/Right/Home/End move and open a tab.
 * - The "⋯" menu belongs to the active tab and sits outside the tablist, so the tablist holds only tabs.
 * - Styles: .view-tabs, .view-tab, .view-tab-count, .view-tab-add in shell/parts.css.
 */
import { DeleteOutlined, EditOutlined, EllipsisOutlined, StarFilled, StarOutlined } from "../icons";
import { Dropdown, type MenuProps } from "antd";
import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { MoreMenu } from "../menus/MoreMenu";
import { nextTabIndex, orderTabs, splitTabs } from "./listBar";

export interface ViewTab {
  key: string;
  label: ReactNode;
  /** Plain name for screen readers and menus when `label` is not a string. */
  name?: string;
  /** Rows the view shows; undefined shows "–" (still counting or unknown), null shows no count at all. */
  count?: number | null;
  starred?: boolean;
  /** Offer the "⋯" menu (rename, star, delete) when this tab is active, e.g. saved views but not built-in ones. */
  editable?: boolean;
  /** Hover text, e.g. what the view shows. */
  title?: string;
}

export interface ViewTabsProps {
  tabs: ViewTab[];
  /** Allow three places including More on a narrow screen. */
  compact?: boolean;
  active: string | null;
  onSelect: (key: string) => void;
  /** Accessible name of the tab row, e.g. "Evidence views". */
  label: string;
  /** Id of the list the tabs control. */
  controls?: string;
  onSaveView?: () => void;
  saveLabel?: string;
  onRename?: (key: string) => void;
  onStar?: (key: string) => void;
  onDelete?: (key: string) => void;
  /** More items for the "⋯" menu, e.g. "Use the current filters". */
  moreItems?: (key: string) => { key: string; label: string; onClick: () => void }[];
  /** Links or buttons at the right-hand end of the row. */
  trailing?: ReactNode;
}

export function ViewTabs({
  tabs, active, onSelect, label, controls, onSaveView, saveLabel = "Save view", onRename, onStar, onDelete, moreItems,
  trailing, compact,
}: ViewTabsProps) {
  const list = useRef<HTMLDivElement>(null);
  const { shown: ordered, more } = splitTabs(orderTabs(tabs), active, compact);
  const activeIndex = ordered.findIndex((t) => t.key === active);
  // One tab stop: the active tab, or the first when none is active.
  const focusIndex = activeIndex < 0 ? 0 : activeIndex;
  const nameOf = (t: ViewTab) => t.name ?? (typeof t.label === "string" ? t.label : t.key);

  function onKey(e: KeyboardEvent, index: number) {
    const next = nextTabIndex(index, e.key, ordered.length);
    if (next === null) return;
    e.preventDefault();
    onSelect(ordered[next].key);
    list.current?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  }

  const current = activeIndex >= 0 ? ordered[activeIndex] : undefined;
  const menuItems: MenuProps["items"] = current?.editable ? [
    ...(onRename ? [{ key: "rename", label: "Rename", icon: <EditOutlined aria-hidden />, onClick: () => onRename(current.key) }] : []),
    ...(onStar ? [{
      key: "star", label: current.starred ? "Stop opening first" : "Open first (star)",
      icon: current.starred ? <StarOutlined aria-hidden /> : <StarFilled aria-hidden />, onClick: () => onStar(current.key),
    }] : []),
    ...(moreItems?.(current.key) ?? []),
    ...(onDelete ? [{ key: "delete", label: "Delete view", danger: true, icon: <DeleteOutlined aria-hidden />,
      onClick: () => onDelete(current.key) }] : []),
  ] : [];

  return (
    <div className="view-tabs">
      <div ref={list} role="tablist" aria-label={label} className="view-tabs-list">
        {ordered.map((t, i) => (
          <button key={t.key} type="button" role="tab" className="view-tab" aria-selected={t.key === active}
            aria-controls={controls} tabIndex={i === focusIndex ? 0 : -1} title={t.title}
            onClick={() => onSelect(t.key)} onKeyDown={(e) => onKey(e, i)}>
            {t.starred && <><span aria-hidden>★</span><span className="sr-only">Starred: </span></>}
            <span className="view-tab-name">{t.label}</span>{" "}
            {t.count !== null && <span className="view-tab-count">{t.count ?? "–"}</span>}
          </button>
        ))}
      </div>
      {!!more.length && (
        <MoreMenu label={`${more.length} more: ${more.map(nameOf).join(", ")}`} className="view-tab-rest"
          items={more.map((t) => ({ key: t.key, label: `${nameOf(t)}${t.count != null ? ` · ${t.count}` : ""}`, onSelect: () => onSelect(t.key) }))}>
          More <span className="view-tab-count">{more.length}</span>
        </MoreMenu>
      )}
      {!!menuItems.length && current && (
        <Dropdown trigger={["click"]} menu={{ items: menuItems }}>
          <button type="button" className="view-tab-more" aria-label={`Manage view ${nameOf(current)}`}
            title={`Manage view ${nameOf(current)}`} aria-haspopup="menu">
            <EllipsisOutlined aria-hidden />
          </button>
        </Dropdown>
      )}
      {onSaveView && <button type="button" className="view-tab-add" onClick={onSaveView}><span aria-hidden>+ </span>{saveLabel}</button>}
      {trailing && <span className="view-tabs-trailing">{trailing}</span>}
    </div>
  );
}
