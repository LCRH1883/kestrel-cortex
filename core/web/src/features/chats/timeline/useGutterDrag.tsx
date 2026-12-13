import type { Virtualizer } from "@tanstack/react-virtual";
import { App as AntApp } from "antd";
import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { DRAG_START_PX, dragRange, edgeScroll, limitWords, rowTimesAt, type RowSpan, type RowTimes } from "./dragSlice";
import { sliceLabel, type Slice } from "./excerpts";
import { rowAtOrAfter, type Row } from "./rows";

interface Press {
  /** Where the button went down, on screen and in the scrolled content. */
  clientY: number;
  contentY: number;
  /** Where the pointer is now (screen): the content under it changes while the page scrolls. */
  lastY: number;
  anchor: RowTimes;
  current: RowTimes;
  started: boolean;
  frame: number;
}

const iso = (ms: number) => new Date(ms).toISOString();

/**
 * Press and drag in the time gutter to choose a time slice across all columns. While dragging, the rows chosen are
 * banded and the times are written in words; near the top or bottom edge the page scrolls. Releasing hands the
 * slice to `onSlice` (the same slice the message menu makes); Escape gives up. A slice longer than the server keeps
 * is not handed on, and says why. The typed form ("Time slice…") stays the keyboard way.
 */
export function useGutterDrag<M>({
  scrollRef,
  rows,
  virtualizer,
  tz,
  onSlice,
}: {
  scrollRef: RefObject<HTMLDivElement | null>;
  rows: Row<M>[];
  virtualizer: Virtualizer<HTMLDivElement, Element>;
  tz: string;
  onSlice?: (s: Slice) => void;
}) {
  const { message } = AntApp.useApp();
  const [drag, setDrag] = useState<{ anchor: RowTimes; current: RowTimes } | null>(null);
  const press = useRef<Press | null>(null);
  const latest = useRef({ rows, onSlice });
  latest.current = { rows, onSlice };
  const stop = useRef<() => void>(() => {});
  useEffect(() => () => stop.current(), []);

  const onPointerDown = useCallback(
    (e: ReactPointerEvent<HTMLDivElement>) => {
      const scroll = scrollRef.current;
      const canvas = scroll?.querySelector<HTMLElement>(".ctl-canvas");
      const target = e.target as HTMLElement;
      if (!scroll || !canvas || !latest.current.onSlice || e.button !== 0 || e.pointerType === "touch") return;
      if (!target.closest(".ctl-gutter")?.closest(".ctl-vrow")) return;

      /** The rows on the page now, with their times. */
      const spans = (): RowSpan[] =>
        virtualizer.getVirtualItems().map((it) => {
          const r = latest.current.rows[it.index];
          const row = r?.kind === "msgs" ? r : null;
          return { start: it.start, end: it.end, first: row?.first ?? null, last: row?.last ?? null };
        });
      const contentY = (clientY: number) => {
        const box = scroll.getBoundingClientRect();
        return Math.min(box.bottom - 1, Math.max(box.top, clientY)) - canvas.getBoundingClientRect().top;
      };
      const anchor = rowTimesAt(spans(), contentY(e.clientY));
      if (!anchor) return;
      e.preventDefault(); // no text selection while dragging
      const y = e.clientY;
      const p: Press = { clientY: y, contentY: contentY(y), lastY: y, anchor, current: anchor, started: false, frame: 0 };
      press.current = p;

      const update = () => {
        const y = contentY(p.lastY);
        const found = rowTimesAt(spans(), y, y >= p.contentY ? 1 : -1);
        if (!found || (found.first === p.current.first && found.last === p.current.last)) return;
        p.current = found;
        setDrag({ anchor: p.anchor, current: found });
      };
      const tick = () => {
        const box = scroll.getBoundingClientRect();
        const by = edgeScroll(p.lastY, box.top, box.bottom);
        if (by) scroll.scrollTop += by;
        update(); // also after a wheel scroll: the row under a still pointer changes
        p.frame = requestAnimationFrame(tick);
      };
      const move = (ev: PointerEvent) => {
        p.lastY = ev.clientY;
        if (!p.started) {
          if (Math.abs(ev.clientY - p.clientY) < DRAG_START_PX) return;
          p.started = true;
          setDrag({ anchor: p.anchor, current: p.current });
          p.frame = requestAnimationFrame(tick);
        }
        update();
      };
      const end = () => {
        cancelAnimationFrame(p.frame);
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        window.removeEventListener("pointercancel", end);
        window.removeEventListener("keydown", key, true);
        press.current = null;
        stop.current = () => {};
        setDrag(null);
      };
      const up = () => {
        const range = p.started ? dragRange(p.anchor, p.current) : null;
        end();
        if (!range) return;
        const words = limitWords(range);
        if (words) message.warning(words);
        else latest.current.onSlice?.({ start: iso(range.start), end: iso(range.end) });
      };
      const key = (ev: KeyboardEvent) => {
        if (ev.key !== "Escape") return;
        ev.stopPropagation();
        end();
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", end);
      window.addEventListener("keydown", key, true);
      stop.current = end;
    },
    [scrollRef, virtualizer, message],
  );

  if (!drag) return { onPointerDown, dragging: false, band: null, chip: null };

  const range = dragRange(drag.anchor, drag.current);
  const over = limitWords(range);
  // The band runs from the first chosen row to the last, wherever they are now (earlier pages may have arrived).
  const from = rowAtOrAfter(rows, range.start);
  let to = rows.length - 1;
  const startsBy = (r: Row<M>) => r.kind === "msgs" && r.first <= range.end;
  while (to > from && !startsBy(rows[to])) to--;
  const top = virtualizer.measurementsCache[from]?.start;
  const bottom = virtualizer.measurementsCache[to]?.end;
  const band =
    top != null && bottom != null && bottom > top ? (
      <div className={`ctl-dragband${over ? " is-over" : ""}`} style={{ top, height: bottom - top }} aria-hidden />
    ) : null;
  const chip = (
    <div className="ctl-dragchip-layer">
      <div className={`ctl-dragchip${over ? " is-over" : ""}`} role="status" aria-live="polite">
        <b>Time slice:</b> {sliceLabel({ start: iso(range.start), end: iso(range.end) }, tz)} ({tz})
        <span className="ctl-dragchip-note">{over || "Release to choose it; Esc to give up."}</span>
      </div>
    </div>
  );
  return { onPointerDown, dragging: true, band, chip };
}
