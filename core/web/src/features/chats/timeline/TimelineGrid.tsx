import { useVirtualizer } from "@tanstack/react-virtual";
import { Alert, Button, Spin } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type MouseEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorText, timelineKeys, useTimeline } from "./api";
import { ColumnHeaders } from "./Columns";
import { BandLabel, GridRow, type Duplicates, type MessageExtras } from "./GridRows";
import type { Slice } from "./excerpts";
import { buildRows, dayKey, sameReadings, messageIndex, rowAtOrAfter, type Band, type Row } from "./rows";
import type { Grouping, Origin, TimelineColumn, TimelineMessage } from "./types";
import { useGutterDrag } from "./useGutterDrag";

const EDGE = 36; // room above and below the rows for "start" / "loading" lines

/** Where to go: a message ("<col>:<seq>") or an instant. `n` changes on every request, even a repeat. */
export interface Jump {
  at?: string;
  msg?: string;
  n: number;
}

/**
 * The shared-row grid of several chats: column headers, virtualised rows loaded in both
 * directions, a pinned label per column for the empty band at the top of the view.
 */
export function TimelineGrid({
  code,
  sources,
  grouping,
  gapMinutes,
  tz,
  jump,
  selected,
  onSelect,
  onLoaded,
  onTopDay,
  extras,
  onExtend,
  messagesRef,
  layers = "",
  reveal = "",
  scopeOpen = "",
  onLayer,
  pickedChat,
  onPickChat,
  onMove,
  onRemove,
  onSlice,
}: {
  code: string;
  sources: string[];
  /** The translation layer shown per column, as the API takes it ("12,,7"); "" for none. */
  layers?: string;
  /** Private imports' sections shown message by message ("4,9"); the others are folded bars. */
  reveal?: string;
  /** Case scope: keys of out-of-scope stretches shown message by message; the others are one row each. */
  scopeOpen?: string;
  /** A column's layer was chosen (null = show no translation there). */
  onLayer?: (label: string, layer: number | null) => void;
  /** The chat shown in the Chat tab, and picking one from its column's name. */
  pickedChat?: string;
  onPickChat?: (label: string) => void;
  /** Move a column by one place (−1 left, 1 right), or take it off the screen. */
  onMove?: (label: string, by: number) => void;
  onRemove?: (label: string) => void;
  grouping: Grouping;
  gapMinutes: number;
  tz: string;
  jump: Jump;
  selected?: string;
  onSelect: (m: TimelineMessage) => void;
  /** Columns and the selected message as loaded, for the headers' owner and the side panel. */
  onLoaded: (columns: TimelineColumn[], message: TimelineMessage | undefined) => void;
  /** Display-zone day of the row at the top of the view. */
  onTopDay?: (day: string | undefined) => void;
  /** Note markers, the selected run and the context menu of each message. */
  extras?: MessageExtras;
  /** Shift+click: extend the run of messages to this one. */
  onExtend?: (m: TimelineMessage) => void;
  /** Receives the loaded messages, for copying and previews. */
  messagesRef?: { current: TimelineMessage[] };
  /** A time slice was chosen by dragging in the time gutter. */
  onSlice?: (s: Slice) => void;
}) {
  const [origin, setOrigin] = useState<Origin>(() => (jump.msg ? { msg: jump.msg } : jump.at ? { at: jump.at } : null));
  // Another layer is another window: load it around the message now at the top, so the place is kept.
  const topId = useRef<string | undefined>(undefined);
  const [shown, setShown] = useState({ layers, reveal, scopeOpen });
  const pending = useRef<Jump | null>(jump.at || jump.msg ? jump : null);
  // Opening or folding a section is another window too, loaded around the same place.
  if (shown.layers !== layers || shown.reveal !== reveal || shown.scopeOpen !== scopeOpen) {
    setShown({ layers, reveal, scopeOpen });
    if (topId.current && !pending.current) {
      setOrigin({ msg: topId.current });
      pending.current = { msg: topId.current, n: jump.n };
    }
  }
  const query = useTimeline(code, sources, origin, shown.layers, shown.reveal, shown.scopeOpen);
  const client = useQueryClient();
  const loaded = query.data?.pages;
  // Keep stale messages out of the inspector, selection actions and clipboard as well as the grid.
  const mixed = loaded?.some(p => !sameReadings(p.columns, loaded[0].columns));
  const pages = mixed ? undefined : loaded;
  const messages = useMemo(() => pages?.flatMap((p) => p.messages) ?? [], [pages]);
  const columns = useMemo(() => pages?.[pages.length - 1]?.columns ?? [], [pages]);
  // Copies of a message that is in an earlier column stay collapsed until opened; other chats start afresh.
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const sourcesKey = sources.join(",");
  useEffect(() => setOpened(new Set()), [sourcesKey]);
  const duplicates = useMemo<Duplicates>(
    () => ({
      titles: columns.map((c) => c.title || c.label),
      opened,
      onToggle: (id) =>
        setOpened((was) => {
          const next = new Set(was);
          if (!next.delete(id)) next.add(id);
          return next;
        }),
    }),
    [columns, opened],
  );
  const folds = pages?.[pages.length - 1]?.folds;
  const hasBefore = !!pages?.[0]?.has_before;
  const hasAfter = !!pages?.[pages.length - 1]?.has_after;
  const rows = useMemo(
    () => buildRows(messages, columns, { grouping, gapMinutes, tz, folds, hasBefore, hasAfter }),
    [messages, columns, grouping, gapMinutes, tz, folds, hasBefore, hasAfter],
  );
  const index = useMemo(() => messageIndex(rows), [rows]);
  const byId = useMemo(() => new Map(messages.map((m) => [m.id, m])), [messages]);
  if (messagesRef) messagesRef.current = messages;

  const scrollRef = useRef<HTMLDivElement>(null);
  const headRef = useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => (rows[i]?.kind === "msgs" ? 52 : 32),
    overscan: 10,
    paddingStart: EDGE,
    paddingEnd: EDGE,
    // Row keys are time buckets, so they survive earlier pages arriving.
    getItemKey: (i) => rows[i]?.key ?? i,
    // When rows are put in front (older page), keep the row at the top of the view where it is.
    anchorTo: "end",
  });

  const selectedMessage = selected ? byId.get(selected) : undefined;
  useEffect(() => onLoaded(columns, selectedMessage), [columns, selectedMessage, onLoaded]);

  // ---- jumps: scroll when the target is in the loaded window, otherwise load a window around it.
  const { hasPreviousPage, hasNextPage, isFetching } = query;
  const scrollTo = useCallback(
    (target: Jump): "done" | "reload" | "wait" => {
      if (!pages) return "wait";
      if (target.msg) {
        let i = index.get(target.msg);
        // A message folded into a Confidential / Ignored section: the window loaded around it is anchored on the bar.
        if (i == null && origin && "msg" in origin && origin.msg === target.msg && !isFetching) {
          const bar = pages.find(p => p.anchor)?.anchor;
          if (bar) i = index.get(bar);
        }
        if (i == null) return "reload";
        const range = virtualizer.range;
        const inView = range && i > range.startIndex && i < range.endIndex;
        virtualizer.scrollToIndex(i, { align: inView ? "auto" : "center" });
        return "done";
      }
      if (target.at) {
        const ms = Date.parse(target.at);
        if (Number.isNaN(ms)) return "done";
        const firstMs = messages.length ? Date.parse(messages[0].at) : Infinity;
        const lastMs = messages.length ? Date.parse(messages[messages.length - 1].at) : -Infinity;
        const covered = (ms >= firstMs || !hasPreviousPage) && (ms <= lastMs || !hasNextPage);
        if (!covered) return "reload";
        const i = Math.min(rowAtOrAfter(rows, ms), rows.length - 1);
        // Show the day divider above the row when there is one.
        const j = i > 0 && rows[i - 1].kind !== "msgs" ? i - 1 : i;
        if (j >= 0) virtualizer.scrollToIndex(j, { align: "start" });
        return "done";
      }
      return "done";
    },
    [pages, index, messages, rows, hasPreviousPage, hasNextPage, virtualizer, origin, isFetching],
  );

  // A new jump request (URL change, search hit, density click, jump to date).
  const lastJump = useRef(jump.n);
  useEffect(() => {
    if (jump.n === lastJump.current) return;
    lastJump.current = jump.n;
    if (!jump.at && !jump.msg) return;
    const result = scrollTo(jump);
    if (result === "done") pending.current = null;
    else {
      pending.current = jump;
      if (result === "reload") setOrigin(jump.msg ? { msg: jump.msg } : { at: jump.at! });
    }
  }, [jump, scrollTo]);

  // A window finished loading: go to the waiting target.
  const [landing, setLanding] = useState(false);
  const landed = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => {
    const target = pending.current;
    if (!target || query.isFetching || !pages) return;
    // One try: a message that is still missing (no longer in these chats) is left alone.
    const result = scrollTo(target);
    pending.current = null;
    if (result !== "done") return;
    // The scroll takes a few frames. Until it lands the view still reads as the top of the window, and loading
    // earlier messages then would shift the rows under it and leave the view near the top instead of at the target.
    setLanding(true);
    clearTimeout(landed.current);
    landed.current = setTimeout(() => setLanding(false), 300);
  }, [pages, query.isFetching, scrollTo]);
  useEffect(() => () => clearTimeout(landed.current), []);

  // ---- loading more near either end. One request at a time.
  const items = virtualizer.getVirtualItems();
  const firstIndex = items[0]?.index;
  const lastIndex = items[items.length - 1]?.index;
  const { fetchPreviousPage, fetchNextPage } = query;
  useEffect(() => {
    if (isFetching || landing || pending.current || firstIndex == null || lastIndex == null) return;
    if (firstIndex <= 3 && hasPreviousPage) fetchPreviousPage();
    else if (lastIndex >= rows.length - 4 && hasNextPage) fetchNextPage();
  }, [firstIndex, lastIndex, rows.length, isFetching, landing, hasPreviousPage, hasNextPage, fetchPreviousPage, fetchNextPage]);

  // ---- the row at the top of the view: its bands are the pinned labels, its day the density mark.
  const top = virtualizer.range?.startIndex ?? firstIndex ?? 0;
  const topRow = rows[top];
  topId.current = (topRow && firstMessage(topRow)) || topId.current;
  const topDay = topRow?.kind === "msgs" ? dayKey(topRow.first, tz) : topRow?.kind === "day" ? topRow.day : undefined;
  useEffect(() => onTopDay?.(topDay), [topDay, onTopDay]);
  const offset = virtualizer.scrollOffset ?? 0;
  const { pins, pinTop } = pinnedBands(rows, items, top, offset);

  // ---- selection and keys
  const order = useMemo(() => messages.map((m) => m.id), [messages]);
  const select = useCallback(
    (m: TimelineMessage, e?: MouseEvent) => {
      if (e?.shiftKey && onExtend) {
        window.getSelection()?.removeAllRanges();
        onExtend(m);
        return;
      }
      if (e && window.getSelection()?.toString()) return; // selecting text to copy is not a click
      onSelect(m);
    },
    [onSelect, onExtend],
  );
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!order.length) return;
    const cur = selected ? order.indexOf(selected) : -1;
    const next = order[Math.min(order.length - 1, Math.max(0, cur + (e.key === "ArrowDown" ? 1 : -1)))];
    const m = byId.get(next);
    if (!m) return;
    onSelect(m);
    const i = index.get(next);
    if (i != null) virtualizer.scrollToIndex(i, { align: "auto" });
    requestAnimationFrame(() =>
      scrollRef.current?.querySelector<HTMLElement>(`[data-msg="${next}"]`)?.focus({ preventScroll: true }),
    );
  };

  const slicing = useGutterDrag({ scrollRef, rows, virtualizer, tz, onSlice });

  const syncHead = () => {
    if (headRef.current && scrollRef.current) headRef.current.scrollLeft = scrollRef.current.scrollLeft;
  };

  if (mixed) {
    const queryKey = timelineKeys.window(code, sourcesKey, origin, shown.layers, shown.reveal, shown.scopeOpen);
    return <Alert type="warning" title="The timeline changed. Reload before continuing."
      action={<Button onClick={() => client.resetQueries({ queryKey, exact: true })}>Reload</Button>} />;
  }
  if (query.isError)
    return (
      <Alert
        className="chat-pad"
        type="error"
        showIcon
        title={errorText(query.error)}
        action={
          origin ? (
            <Button size="small" onClick={() => setOrigin(null)}>
              Show from the start
            </Button>
          ) : undefined
        }
      />
    );
  if (query.isPending) return <Spin className="chat-pad" />;

  const style = { "--ctl-cols": columns.length } as CSSProperties;
  const size = virtualizer.getTotalSize();
  const focusId = selected && index.has(selected) ? selected : (topRow && firstMessage(topRow)) || order[0];

  return (
    <div className="ctl-main" style={style}>
      <div ref={headRef} className="ctl-head">
        <ColumnHeaders code={code} columns={columns} zone={tz} onLayer={onLayer} picked={pickedChat} onPick={onPickChat} onMove={onMove} onRemove={onRemove} />
      </div>
      {!rows.length ? (
        <p className="muted chat-pad">These chats have no messages with a readable time.</p>
      ) : (
        <div
          ref={scrollRef}
          className={`ctl-scroll${onSlice ? " ctl-can-slice" : ""}${slicing.dragging ? " is-slicing" : ""}`}
          role="grid"
          aria-label="Messages of the chosen chats side by side in time order, ↑↓ to move"
          aria-colcount={columns.length + 1}
          onScroll={syncHead}
          onKeyDown={onKeyDown}
          onPointerDown={slicing.onPointerDown}
        >
          {slicing.chip}
          <div className="ctl-pins" aria-live="off">
            <div className="ctl-grid" style={{ transform: `translateY(${pinTop}px)` }}>
              <span className="ctl-gutter" />
              {pins.map((b, c) => (
                <span key={c} className="ctl-pin">
                  {b && <BandLabel band={b} pinned />}
                </span>
              ))}
            </div>
          </div>
          <div className="ctl-canvas" style={{ height: size }}>
            {slicing.band}
            <div className="ctl-edge" style={{ top: 0 }}>
              {query.isFetchingPreviousPage
                ? "Loading earlier messages…"
                : hasPreviousPage
                  ? "Earlier messages load as you scroll"
                  : "Start of these chats"}
            </div>
            {items.map((item) => (
              <div
                key={item.key}
                data-index={item.index}
                ref={virtualizer.measureElement}
                className="ctl-vrow"
                style={{ transform: `translateY(${item.start}px)` }}
              >
                <GridRow row={rows[item.index]} tz={tz} selected={selected} focusId={focusId} onSelect={select} extras={extras} duplicates={duplicates} />
              </div>
            ))}
            <div className="ctl-edge" style={{ top: size - EDGE }}>
              {query.isFetchingNextPage
                ? "Loading later messages…"
                : hasNextPage
                  ? "Later messages load as you scroll"
                  : "End of these chats"}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

type VItem = { index: number; start: number; end: number };

/**
 * The empty-band label to pin at the top of each column. A band whose own label row is in view
 * already shows its words there, so it gets no pin (no duplicate). The pins sit below the
 * "start of these chats" line and below dividers at the top, never over them.
 */
export function pinnedBands<M>(rows: Row<M>[], items: VItem[], top: number, offset: number) {
  const byIndex = new Map(items.map((it) => [it.index, it]));
  const topRow = rows[top];
  const cols = topRow?.bands.length ?? 0;
  // First message row at or below the top (dividers between are skipped).
  let first = top;
  while (first < rows.length && rows[first].kind !== "msgs") first++;
  const firstRow = rows[first];
  const firstItem = byIndex.get(first);
  const pins: (Band | null)[] = [];
  for (let c = 0; c < cols; c++) {
    const b = topRow.bands[c];
    if (!b) {
      pins.push(null);
      continue;
    }
    // Where this band's words are written in place: its first row, when that is at or below the top.
    const cell = firstRow?.kind === "msgs" ? firstRow.cells[c] : undefined;
    const ownRowInView = cell && cell.kind !== "msgs" && cell.first && cell.band.id === b.id && firstItem && firstItem.start >= offset;
    pins.push(ownRowInView ? null : b);
  }
  // Push the pins below the top edge line and any dividers in view at the top.
  let pinTop = Math.max(0, EDGE - offset);
  for (let i = top; i < rows.length && rows[i].kind !== "msgs"; i++) {
    const it = byIndex.get(i);
    if (it) pinTop = Math.max(pinTop, it.end - offset);
  }
  return { pins, pinTop };
}

function firstMessage(row: ReturnType<typeof buildRows<TimelineMessage>>[number]) {
  if (row.kind !== "msgs") return undefined;
  for (const c of row.cells) if (c.kind === "msgs") return c.messages[0]?.id;
  return undefined;
}
