import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import * as vis from "vis-timeline/standalone";
import type { DataGroup, DataItem, DataSetDataGroup, DataSetDataItem, TimelineOptions } from "vis-timeline/standalone";
import "vis-timeline/styles/vis-timeline-graph2d.min.css";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { fitItems, groupLabel } from "../timeline/TimelineCanvas";
import { isoDay, localDate } from "../timeline/adapter";
import "../timeline/timeline.css";
import { uncertainText } from "./api";
import type { StorylineItem, StorylineLink, StorylineResponse } from "./types";

export interface StorylineCanvasHandle {
  fit: () => void;
  zoomIn: () => void;
  zoomOut: () => void;
  /** Centre an item without changing the zoom; false when it is not drawn. */
  focus: (id: string) => boolean;
}

interface Props {
  items: StorylineItem[];
  lanes: StorylineResponse["lanes"];
  links: StorylineLink[];
  selected?: string;
  /** Items linked to the selection by a recorded relation. */
  linked: Set<string>;
  from?: string;
  to?: string;
  onSelect: (id: string) => void;
  onRange: (from: string, to: string) => void;
  summary: string;
  code: string;
  onOpenIncident: (localId: string) => void;
}

const { Timeline } = vis;
const DataSet = (vis as unknown as { DataSet: new <T>() => T }).DataSet;
const DAY = 24 * 60 * 60 * 1000;
const FALLBACK_LANE = "__other";

function el(tag: string, cls: string, text?: string): HTMLElement {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Item tags in words: the focal role, the date precision and the dispute state (never colour or hatching alone). */
export function storylineTags(it: StorylineItem): string[] {
  const tags: string[] = [];
  if (it.role) tags.push(it.role);
  const u = uncertainText(it);
  if (u) tags.push(u);
  if (it.disputed) tags.push("Disputed");
  return tags;
}

/** The vis id of one placement: an event can sit in more than one lane, so the id carries its lane. */
const visId = (it: StorylineItem) => `${it.id}@@${it.lane}`;
const itemOf = (vid: string) => vid.split("@@")[0];

function content(it: StorylineItem): HTMLElement {
  const box = el("span", "tl-c sl-c");
  box.dataset.item = it.id;
  const [role, ...others] = it.role ? storylineTags(it) : ["", ...storylineTags(it)];
  for (const t of others) box.appendChild(el("span", `tl-tag${t === "Disputed" ? " tl-tag--disputed" : ""}`, t));
  box.appendChild(el("span", "tl-label", it.label));
  // The role comes last, so a long one never pushes the event's own words out of the box.
  if (role) box.appendChild(el("span", `tl-tag sl-role${/counterexample/i.test(role) ? " sl-tag--counter" : ""}`, role));
  return box;
}

function className(it: StorylineItem, selected?: string, linked?: Set<string>): string {
  return [
    "tl-item",
    "tl-event",
    it.uncertain ? "tl-uncertain" : "",
    it.disputed ? "tl-disputed" : "",
    /counterexample/i.test(it.role) ? "sl-counter" : "",
    linked?.has(it.id) ? "tl-linked" : "",
    it.id === selected ? "tl-selected" : "",
  ]
    .filter(Boolean)
    .join(" ");
}

interface Line {
  id: string;
  d: string;
  label: string;
  active: boolean;
  lx: number;
  ly: number;
}

/**
 * The storyline: vis-timeline with one group per lane. vis-timeline draws no edges, so recorded links are drawn as
 * an SVG overlay from the items' DOM boxes after every redraw (the Links table under it lists the same links).
 */
export const StorylineCanvas = forwardRef<StorylineCanvasHandle, Props>(function StorylineCanvas(
  { items, lanes, links, selected, linked, from, to, onSelect, onRange, summary, code, onOpenIncident },
  ref,
) {
  const wrap = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const tl = useRef<vis.Timeline | null>(null);
  const itemSet = useRef(new DataSet<DataSetDataItem>());
  const groupSet = useRef(new DataSet<DataSetDataGroup>());
  const handlers = useRef({ onSelect, onRange, onOpenIncident });
  handlers.current = { onSelect, onRange, onOpenIncident };
  const drawn = useRef(items);
  drawn.current = items;
  const fitted = useRef(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [clip, setClip] = useState<{
    x: number;
    y: number;
    w: number;
    h: number;
  } | null>(null);
  const linkRef = useRef({ links, selected });
  linkRef.current = { links, selected };

  const drawLinks = useCallback(() => {
    const w = wrap.current;
    if (!w) return;
    const origin = w.getBoundingClientRect();
    const centre = w.querySelector(".vis-panel.vis-center")?.getBoundingClientRect();
    if (centre)
      setClip({
        x: centre.left - origin.left,
        y: centre.top - origin.top,
        w: centre.width,
        h: centre.height,
      });
    const boxes = new Map<string, DOMRect>();
    w.querySelectorAll<HTMLElement>(".sl-c[data-item]").forEach((c) => {
      const item = c.closest(".vis-item");
      const id = c.dataset.item!;
      // A point's mark, not its text: a line starts and ends at the date.
      if (item && !boxes.has(id)) boxes.set(id, (item.querySelector(".vis-dot") ?? item).getBoundingClientRect());
    });
    const { links: ls, selected: sel } = linkRef.current;
    const out: Line[] = [];
    for (const l of ls) {
      const a = boxes.get(l.from);
      const b = boxes.get(l.to);
      if (!a || !b) continue;
      const x1 = a.left + a.width / 2 - origin.left;
      const y1 = a.top + a.height / 2 - origin.top;
      const x2 = b.left + b.width / 2 - origin.left;
      const y2 = b.top + b.height / 2 - origin.top;
      const bend = Math.max(24, Math.abs(x2 - x1) / 3);
      const d = `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`;
      out.push({
        id: l.id,
        d,
        label: l.label,
        active: !!sel && (l.from === sel || l.to === sel),
        lx: (x1 + x2) / 2,
        ly: (y1 + y2) / 2,
      });
    }
    setLines(out);
  }, []);

  useEffect(() => {
    const options: TimelineOptions = {
      editable: false,
      selectable: true,
      multiselect: false,
      stack: true,
      showCurrentTime: false,
      // Between days and months the axis would otherwise show no dates at all.
      showWeekScale: true,
      format: { minorLabels: { week: "D MMM" } },
      groupOrder: "order",
      align: "left",
      orientation: { axis: "top", item: "top" },
      minHeight: 200,
      maxHeight: 520,
      verticalScroll: true,
      zoomKey: "ctrlKey",
      zoomMin: 3 * DAY,
      zoomMax: 200 * 365 * DAY,
      margin: { item: { horizontal: 4, vertical: 8 }, axis: 6 },
      tooltip: { followMouse: true, delay: 300 },
      xss: { disabled: false },
    };
    const t = new Timeline(box.current!, itemSet.current, groupSet.current, options);
    // vis-timeline would fit the marks alone once it has data; fitItems leaves room for their text.
    (t as unknown as { initialFitDone: boolean }).initialFitDone = true;
    t.on("select", (p: { items: (string | number)[] }) => {
      if (p.items.length) handlers.current.onSelect(itemOf(String(p.items[0])));
    });
    let timer: ReturnType<typeof setTimeout> | undefined;
    t.on("rangechanged", (p: { start: Date; end: Date; byUser: boolean }) => {
      if (!p.byUser) return;
      clearTimeout(timer);
      timer = setTimeout(() => handlers.current.onRange(isoDay(p.start), isoDay(p.end)), 600);
    });
    let frame = 0;
    t.on("changed", () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(drawLinks);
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
      cancelAnimationFrame(frame);
      ro.disconnect();
      t.destroy();
      tl.current = null;
      fitted.current = false;
    };
  }, [drawLinks]);

  useEffect(() => {
    const t = tl.current;
    if (!t) return;
    const laneIds = new Set(lanes.map((l) => l.id));
    const usedFallback = items.some((i) => !laneIds.has(i.lane));
    const nextGroups: DataGroup[] = lanes.map((l) => {
      const c = groupLabel(l.label, code, (id) => handlers.current.onOpenIncident(id));
      c.classList.add("sl-lane");
      if (l.note) c.appendChild(el("span", "sl-lane-note", l.note));
      return {
        id: l.id,
        content: c as unknown as string,
        order: l.order,
      } as DataGroup;
    });
    if (usedFallback)
      nextGroups.push({
        id: FALLBACK_LANE,
        content: el("span", "tl-group", "Other") as unknown as string,
        order: 9999,
      } as DataGroup);
    const next: DataItem[] = items.map((it) => {
      const range = it.display === "range" && !!it.end;
      return {
        id: visId(it),
        group: laneIds.has(it.lane) ? it.lane : FALLBACK_LANE,
        start: it.start,
        ...(range ? { end: it.end! } : {}),
        type: range ? "range" : "point",
        content: content(it) as unknown as string,
        title: [dateText(it.date_label), ...storylineTags(it), it.label].filter(Boolean).join("\n"),
        className: className(it, selected, linked),
      };
    });
    const keep = new Set(next.map((n) => n.id));
    itemSet.current.remove(itemSet.current.getIds().filter((id: string | number) => !keep.has(id as string)));
    const gKeep = new Set(nextGroups.map((g) => g.id));
    groupSet.current.remove(groupSet.current.getIds().filter((id: string | number) => !gKeep.has(id)));
    groupSet.current.update(nextGroups);
    itemSet.current.update(next);
    t.setSelection(selected ? items.filter((i) => i.id === selected).map(visId) : []);
    if (!fitted.current && items.length) {
      fitted.current = true;
      if ((!from || !to) && box.current) fitItems(t, box.current, items);
    }
    requestAnimationFrame(drawLinks);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, lanes, selected, linked, links]);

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
    fit: () => tl.current && box.current && fitItems(tl.current, box.current, drawn.current),
    zoomIn: () => tl.current?.zoomIn(0.5, { animation: false }),
    zoomOut: () => tl.current?.zoomOut(0.5, { animation: false }),
    focus: (id: string) => {
      const t = tl.current;
      const vid = items.find((i) => i.id === id);
      if (!t || !vid || !itemSet.current.get(visId(vid))) return false;
      t.focus(visId(vid), { zoom: false, animation: false });
      return true;
    },
  }));

  return (
    <div className="sl-canvas-wrap" ref={wrap}>
      <div ref={box} className="tl-canvas sl-canvas" role="img" aria-label={summary} />
      {clip && lines.length > 0 && (
        <svg className="sl-overlay" aria-hidden width="100%" height="100%">
          <defs>
            <clipPath id="sl-clip">
              <rect x={clip.x} y={clip.y} width={clip.w} height={clip.h} />
            </clipPath>
            <marker id="sl-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" className="sl-arrow" />
            </marker>
          </defs>
          <g clipPath="url(#sl-clip)">
            {lines.map((l) => (
              <g key={l.id} className={`sl-link${l.active ? " sl-link--active" : ""}`}>
                <path d={l.d} markerEnd="url(#sl-arrow)" />
                {l.active && (
                  <text x={l.lx} y={l.ly - 4} textAnchor="middle">
                    {l.label}
                  </text>
                )}
              </g>
            ))}
          </g>
        </svg>
      )}
    </div>
  );
});
