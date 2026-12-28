import { Button, Tabs, Tooltip } from "antd";
import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { PopOutIcon } from "../icons";
import { nextTabIndex } from "../lists/listBar";
import type { ContextMenuItem } from "../menus/ContextMenu";
import { MoreMenu } from "../menus/MoreMenu";
import { usePopOut } from "../popout/popOut";
import { fitPills } from "./fitPills";
import type { ExtraState, PanelTab, SidePanel } from "./Workspace";

/** A side panel: its header (a title, or the item's parts as pills, then AI, pop out and ⋯) and what is open. */
export function PanelBody({ spec, extra, lead }: {
  spec: SidePanel;
  extra?: ExtraState;
  /** LeftPanelLead: shown above the content (and above every tab's content). */
  lead?: ReactNode;
}) {
  const active = extra?.extras.find((e) => e.key === extra.active);
  const popOut = usePopOut(active ? active.popOut : spec.popOut);
  const buttons = (rest: ContextMenuItem[] = []) => {
    const menu = [...rest, ...(rest.length && spec.menu?.length ? [{ type: "divider" as const }] : []), ...(spec.menu ?? [])];
    return (
      <span className="ws-head-extra">
        {spec.extra}
        {extra?.extras.map((e) => (
          <Button key={e.key} type="text" size="small" className="ws-extra" icon={e.icon} aria-pressed={extra.active === e.key}
            aria-label={e.name} title={e.name} onClick={() => extra.choose(extra.active === e.key ? null : e.key)}>
            <span className="ws-extra-word">{e.label}</span>
          </Button>
        ))}
        {popOut && (
          <Tooltip title="Open in its own window" placement="bottomRight">
            <Button type="text" size="small" icon={<PopOutIcon />} aria-label="Open in its own window"
              onClick={() => { popOut(); if (active) extra?.choose(null); }} />
          </Tooltip>
        )}
        {!!menu.length && <MoreMenu label={rest.length ? "More parts and actions" : "More actions"} items={menu} />}
      </span>
    );
  };
  const extraBody = active && <div className="ws-body ws-extra-body">{active.children}</div>;
  if (spec.tabs?.length) {
    return (
      <>
        <Tabs
          className={`ws-tabs${active ? " ws-tabs-covered" : ""}`}
          size="small"
          activeKey={spec.activeTab}
          items={lead ? spec.tabs.map((t) => ({ ...t, children: <>{lead}{t.children}</> })) : spec.tabs}
          renderTabBar={(bar) => (
            <PanelPills
              id={(bar as { id?: string }).id ?? ""}
              tabs={spec.tabs!}
              open={spec.activeTab ?? spec.tabs![0].key}
              covered={!!active}
              onOpen={(key) => {
                if (active) extra?.choose(null);
                if (key !== spec.activeTab) spec.onTabChange?.(key);
              }}
              end={buttons}
            />
          )}
        />
        {extraBody}
      </>
    );
  }
  return (
    <>
      <header className="ws-head">
        <span className="ws-head-title">{spec.title}</span>
        {buttons()}
      </header>
      <div className="ws-body" hidden={!!active}>
        {lead}
        {spec.content}
      </div>
      {extraBody}
    </>
  );
}

const plainName = (t: PanelTab) => t.name ?? (typeof t.label === "string" ? t.label : t.key);

/** The item's parts as pills. The ones that do not fit are the first entries of the header's ⋯ menu. */
function PanelPills({ id, tabs, open, covered, onOpen, end }: {
  id: string;
  tabs: PanelTab[];
  open: string;
  /** An extra view covers the content: no pill is current. */
  covered: boolean;
  onOpen: (key: string) => void;
  end: (rest: ContextMenuItem[]) => ReactNode;
}) {
  const row = useRef<HTMLDivElement>(null);
  const measure = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [widths, setWidths] = useState<number[]>([]);
  const names = tabs.map((t) => t.key).join("\n");
  useLayoutEffect(() => {
    const list = row.current, ruler = measure.current;
    if (!list || !ruler) return;
    const read = () => {
      const next = [...ruler.children].map((el) => (el as HTMLElement).offsetWidth);
      setWidths((old) => (old.length === next.length && old.every((w, i) => w === next[i]) ? old : next));
      setRoom(list.clientWidth);
    };
    read();
    const seen = new ResizeObserver(read);
    seen.observe(list);
    seen.observe(ruler);
    return () => seen.disconnect();
  }, [names]);

  const at = tabs.findIndex((t) => t.key === open);
  const fits = widths.length === tabs.length ? fitPills(widths, at, room) : tabs.map((_, i) => i);
  const shown = fits.map((i) => tabs[i]).filter(Boolean);
  const rest = tabs.filter((t) => !shown.includes(t));
  const focusAt = Math.max(0, shown.findIndex((t) => t.key === open));

  function onKey(e: KeyboardEvent, index: number) {
    const next = nextTabIndex(index, e.key, shown.length);
    if (next === null) return;
    e.preventDefault();
    onOpen(shown[next].key);
    row.current?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  }
  return (
    <div className="ant-tabs-nav ws-pills">
      <div ref={row} role="tablist" className="ws-pills-list">
        {shown.map((t, i) => (
          <button key={t.key} type="button" role="tab" id={`${id}-tab-${t.key}`} className={`ws-pill${tabs.length === 1 ? " is-only" : ""}`}
            aria-selected={!covered && t.key === open} aria-controls={`${id}-panel-${t.key}`} tabIndex={i === focusAt ? 0 : -1}
            onClick={() => onOpen(t.key)} onKeyDown={(e) => onKey(e, i)}>
            {t.label}
          </button>
        ))}
      </div>
      <div ref={measure} className="ws-pills-measure" aria-hidden inert>
        {tabs.map((t) => <span key={t.key} className="ws-pill">{t.label}</span>)}
      </div>
      {end(rest.map((t) => ({ key: `part-${t.key}`, label: plainName(t), onSelect: () => onOpen(t.key) })))}
    </div>
  );
}
