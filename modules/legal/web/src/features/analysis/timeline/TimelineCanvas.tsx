import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as vis from "vis-timeline/standalone";
import type { DataGroup, DataItem, DataSetDataGroup, DataSetDataItem, TimelineOptions } from "vis-timeline/standalone";
import "vis-timeline/styles/vis-timeline-graph2d.min.css";
import type { Dimension, TimelineGroup, TimelineItem } from "./api";
import type { TimelineMenu } from "./timelineMenus";
import { isoDay, itemTags, localDate, whenText, describesText } from "./adapter";

export interface TimelineCanvasHandle {
  fit: () => void;
  zoomIn: () => void;
  zoomOut: () => void;
  /** Centre an item without changing the zoom (no-op when it is not drawn). */
  focus: (id: string) => boolean;
}

interface Props {
  items: TimelineItem[];
  groups: TimelineGroup[];
  dimension: Dimension;
  selected?: string;
  /** Items linked to the selection (an event's later accounts, or an account's event). */
  linked: Set<string>;
  /** Window from the URL (YYYY-MM-DD, inclusive); when absent the canvas fits its items. */
  from?: string;
  to?: string;
  onSelect: (id: string) => void;
  /** Debounced: the user panned or zoomed to this window. */
  onRange: (from: string, to: string) => void;
  summary: string;
  /** The timeline's context menu: right-click an item. */
  menu?: TimelineMenu;
}

// The standalone bundle carries its own DataSet (its typings only re-export the vis-data type).
const { Timeline } = vis;
const DataSet = (vis as unknown as { DataSet: new <T>() => T }).DataSet;

const DAY = 24 * 60 * 60 * 1000;
const FALLBACK_GROUP = "__other";

function el(tag: string, cls: string, text?: string): HTMLElement {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Item body as DOM nodes (textContent only: labels are never parsed as HTML). */
function content(item: TimelineItem, dimension: Dimension): HTMLElement {
  const box = el("span", "tl-c");
  for (const t of itemTags(item, dimension)) box.appendChild(el("span", `tl-tag${t.startsWith("Disputed") ? " tl-tag--disputed" : ""}`, t));
  // The described date comes before the label so it stays readable when the label is cut short.
  if (item.type === "account" && item.describes) box.appendChild(el("span", "tl-describes", `describes ${item.describes.date_label}`));
  box.appendChild(el("span", "tl-label", item.label));
  return box;
}

function title(item: TimelineItem): string {
  return [whenText(item), item.timezone && item.time ? `time zone ${item.timezone}` : "", describesText(item) ?? "", item.label]
    .filter(Boolean)
    .join("\n");
}

function className(item: TimelineItem, selected?: string, linked?: Set<string>): string {
  return [
    "tl-item",
    item.type === "account" ? "tl-account" : "tl-event",
    item.uncertain || item.range_meaning === "between" ? "tl-uncertain" : "",
    item.disputed ? "tl-disputed" : "",
    linked?.has(item.id) ? "tl-linked" : "",
    item.id === selected ? "tl-selected" : "",
  ]
    .filter(Boolean)
    .join(" ");
}

function visItem(item: TimelineItem, groupIds: Set<string>, dimension: Dimension, selected?: string, linked?: Set<string>): DataItem {
  const range = item.display === "range" && !!item.end;
  return {
    id: item.id,
    group: groupIds.has(item.group) ? item.group : FALLBACK_GROUP,
    start: item.start!,
    ...(range ? { end: item.end! } : {}),
    type: range ? "range" : "box",
    content: content(item, dimension) as unknown as string,
    title: title(item),
    className: className(item, selected, linked),
  };
}

function groupLabel(text: string): HTMLElement {
  return el("span", "tl-group", text);
}

/** The vis-timeline canvas: read-only, select only, no "today" marker. */
export const TimelineCanvas = forwardRef<TimelineCanvasHandle, Props>(function TimelineCanvas(
  { items, groups, dimension, selected, linked, from, to, onSelect, onRange, summary, menu },
  ref,
) {
  const box = useRef<HTMLDivElement>(null);
  const tl = useRef<vis.Timeline | null>(null);
  const itemSet = useRef(new DataSet<DataSetDataItem>());
  const groupSet = useRef(new DataSet<DataSetDataGroup>());
  const handlers = useRef({ onSelect, onRange });
  handlers.current = { onSelect, onRange };
  /** The item under the last right-click (vis-timeline reports it before the event reaches React). */
  const pointed = useRef<string | undefined>(undefined);
  const fitted = useRef(false);
  const hasTime = items.some((i) => !!i.time);

  useEffect(() => {
    const options: TimelineOptions = {
      editable: false,
      selectable: true,
      multiselect: false,
      stack: true,
      showCurrentTime: false,
      groupOrder: "order",
      align: "left",
      orientation: { axis: "top", item: "top" },
      height: "100%",
      verticalScroll: true,
      zoomKey: "ctrlKey",
      zoomMin: 3 * DAY,
      zoomMax: 200 * 365 * DAY,
      margin: { item: { horizontal: 4, vertical: 6 }, axis: 6 },
      tooltip: { followMouse: true, delay: 300 },
      xss: { disabled: false },
    };
    const t = new Timeline(box.current!, itemSet.current, groupSet.current, options);
    t.on("select", (p: { items: (string | number)[] }) => {
      if (p.items.length) handlers.current.onSelect(String(p.items[0]));
    });
    t.on("contextmenu", (p: { item: string | number | null }) => {
      pointed.current = p.item == null ? undefined : String(p.item);
      if (pointed.current) handlers.current.onSelect(pointed.current);
    });
    let timer: ReturnType<typeof setTimeout> | undefined;
    t.on("rangechanged", (p: { start: Date; end: Date; byUser: boolean }) => {
      if (!p.byUser) return;
      clearTimeout(timer);
      timer = setTimeout(() => handlers.current.onRange(isoDay(p.start), isoDay(p.end)), 600);
    });
    tl.current = t;
    let wasEmpty = true;
    const ro = new ResizeObserver(() => {
      const r = box.current?.getBoundingClientRect();
      const empty = !r || r.width === 0 || r.height === 0;
      if (wasEmpty && !empty) t.redraw();
      wasEmpty = empty;
    });
    if (box.current) ro.observe(box.current);
    return () => {
      clearTimeout(timer);
      ro.disconnect();
      t.destroy();
      tl.current = null;
    };
  }, []);

  // Recorded times allow zooming into hours; otherwise stop at days so no time of day is implied.
  useEffect(() => {
    tl.current?.setOptions({ zoomMin: hasTime ? 60 * 60 * 1000 : 3 * DAY });
  }, [hasTime]);

  // Groups and items.
  useEffect(() => {
    const t = tl.current;
    if (!t) return;
    const groupIds = new Set(groups.map((g) => g.id));
    const usedFallback = items.some((i) => !groupIds.has(i.group));
    const nextGroups: DataGroup[] = groups
      .filter((g) => items.some((i) => i.group === g.id))
      .map((g) => ({ id: g.id, content: groupLabel(g.label) as unknown as string, order: g.order }) as DataGroup);
    if (usedFallback) nextGroups.push({ id: FALLBACK_GROUP, content: groupLabel("Other") as unknown as string, order: 9999 } as DataGroup);
    const next = items.map((i) => visItem(i, groupIds, dimension, selected, linked));
    const keep = new Set(next.map((n) => n.id));
    itemSet.current.remove(itemSet.current.getIds().filter((id: string | number) => !keep.has(id as string)));
    const gKeep = new Set(nextGroups.map((g) => g.id));
    groupSet.current.remove(groupSet.current.getIds().filter((id: string | number) => !gKeep.has(id)));
    groupSet.current.update(nextGroups);
    itemSet.current.update(next);
    t.setSelection(selected && keep.has(selected) ? [selected] : []);
    if (!fitted.current && items.length) {
      fitted.current = true;
      if (!from || !to) t.fit({ animation: false });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, groups, dimension, selected, linked]);

  // Window from the URL (left panel inputs, or a shared link). Our own rangechanged writes land within a day.
  useEffect(() => {
    const t = tl.current;
    if (!t || !from || !to) return;
    const start = localDate(from);
    const end = localDate(to);
    if (end <= start) return;
    const w = t.getWindow();
    if (Math.abs(w.start.getTime() - start.getTime()) > DAY || Math.abs(w.end.getTime() - end.getTime()) > DAY) {
      t.setWindow(start, end, { animation: false });
    }
  }, [from, to]);

  useImperativeHandle(ref, () => ({
    fit: () => tl.current?.fit({ animation: false }),
    zoomIn: () => tl.current?.zoomIn(0.5, { animation: false }),
    zoomOut: () => tl.current?.zoomOut(0.5, { animation: false }),
    focus: (id: string) => {
      const t = tl.current;
      if (!t || !itemSet.current.get(id)) return false;
      t.focus(id, { zoom: false, animation: false });
      return true;
    },
  }));

  return (
    <div
      ref={box}
      className="tl-canvas"
      role="img"
      aria-label={summary}
      onContextMenu={(e) => pointed.current && menu?.bind(pointed.current).onContextMenu(e)}
    />
  );
});
