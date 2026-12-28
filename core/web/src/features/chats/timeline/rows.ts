/**
 * The side-by-side row model: every column shares one list of rows built from the merged,
 * time-ordered message stream (like a side-by-side diff). Pure: no React, no runtime imports,
 * so it runs under `node --test` as well as in the app. Time-zone math uses Intl only.
 */
import type { Grouping, TimelineColumn, TimelineMessage } from "./types";

type Reading = Pick<TimelineColumn, "label" | "version" | "generation" | "offset_seconds"> & {
  translation?: { id: number } | null;
};

export function sameReadings(a: Reading[], b: Reading[]) {
  return a.length === b.length && a.every((c, i) =>
    c.label === b[i].label && c.version === b[i].version && c.generation === b[i].generation &&
    c.offset_seconds === b[i].offset_seconds && c.translation?.id === b[i].translation?.id
  );
}

export type RowMessage = Pick<TimelineMessage, "id" | "col" | "seq" | "at">;
export type RowColumn = Pick<TimelineColumn, "col" | "coverage_start" | "coverage_end">;

export interface RowOptions {
  grouping: Grouping;
  /** A pause longer than this between consecutive rows becomes one divider across all columns. */
  gapMinutes: number;
  /** IANA zone for day dividers, hour/day grouping and labels. */
  tz: string;
  /** Out-of-scope stretches of the case scope, each one row at its start (folded or opened). */
  folds?: RowFold[];
  /** Whether more messages load before / after these: a fold at an edge waits until it is reached. */
  hasBefore?: boolean;
  hasAfter?: boolean;
}

/** An out-of-scope stretch of time (case scope): Excluded, or outside every Included window. */
export interface RowFold {
  key: string;
  status: "excluded" | "not_included";
  name: string;
  /** Inclusive; null = from the beginning. */
  start: string | null;
  /** Exclusive; null = to the end. */
  end: string | null;
  /** Messages in it per column. */
  counts: number[];
  open: boolean;
}

/**
 * A run of empty cells in one column. "none": inside the chat's coverage with no message (dotted
 * rail); "outside": before the chat's first or after its last message (hatched).
 */
export interface Band {
  id: string;
  col: number;
  kind: "none" | "outside";
  side?: "before" | "after";
  /** "none": the column's next message, when it is loaded. */
  until: string | null;
  label: string;
}

export type Cell<M> =
  | { kind: "msgs"; messages: M[] }
  | { kind: "none" | "outside"; band: Band; /** First row of the band: the label is written here. */ first: boolean };

interface RowBase {
  key: string;
  /** Per column, the empty band this row is in (null when the column has a message here). */
  bands: (Band | null)[];
}

export interface DayRow extends RowBase {
  kind: "day";
  day: string;
  label: string;
}

export interface SilenceRow extends RowBase {
  kind: "silence";
  from: string;
  to: string;
  label: string;
}

export interface MessageRow<M> extends RowBase {
  kind: "msgs";
  /** First and last instant in the row (epoch ms). */
  first: number;
  last: number;
  /** Gutter label in the display zone ("15:02", "15:00–15:59", or "" for day grouping). */
  time: string;
  cells: Cell<M>[];
  /** Messages from 2+ columns share this row at this precision; their order is not known. */
  same: "minute" | "hour" | "day" | null;
}

export interface ScopeRow extends RowBase {
  kind: "scope";
  fold: RowFold;
  label: string;
}

export type Row<M = RowMessage> = DayRow | SilenceRow | ScopeRow | MessageRow<M>;

// ---------------------------------------------------------------- zone math (Intl only)

const partsFmt = new Map<string, Intl.DateTimeFormat>();

function partsFor(tz: string) {
  let f = partsFmt.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    partsFmt.set(tz, f);
  }
  return f;
}

export interface ZoneParts {
  y: number;
  mo: number;
  d: number;
  h: number;
  mi: number;
  s: number;
  /** Minutes east of UTC at that instant. */
  offset: number;
}

/** Wall-clock parts of an instant in a zone. */
export function zoneParts(ms: number, tz: string): ZoneParts {
  const p: Record<string, number> = {};
  for (const part of partsFor(tz).formatToParts(new Date(ms))) {
    if (part.type !== "literal") p[part.type] = Number(part.value);
  }
  const h = p.hour === 24 ? 0 : p.hour;
  const wall = Date.UTC(p.year, p.month - 1, p.day, h, p.minute, p.second);
  const offset = Math.round((wall - Math.floor(ms / 1000) * 1000) / 60000);
  return { y: p.year, mo: p.month, d: p.day, h, mi: p.minute, s: p.second, offset };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Calendar day of an instant in a zone: "2026-03-08". */
export function dayKey(ms: number, tz: string) {
  const p = zoneParts(ms, tz);
  return `${p.y}-${pad(p.mo)}-${pad(p.d)}`;
}

/** "15:02" (or "15:02:09") in a zone. */
export function clock(ms: number, tz: string, seconds = false) {
  const p = zoneParts(ms, tz);
  return seconds ? `${pad(p.h)}:${pad(p.mi)}:${pad(p.s)}` : `${pad(p.h)}:${pad(p.mi)}`;
}

/**
 * A wall-clock time in a zone ("2026-03-08T02:30", seconds optional) -> epoch ms. A time that
 * happens twice (clock went back) is the first one; a time skipped when the clock went forward
 * is moved forward by the gap (02:30 -> 03:30). Null when unreadable.
 */
export function zonedToUtc(local: string, tz: string): number | null {
  const m = local.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?$/);
  if (!m) return null;
  const wall = Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0), +(m[6] ?? 0));
  const guess = wall - zoneParts(wall, tz).offset * 60000;
  const t = wall - zoneParts(guess, tz).offset * 60000;
  const p = zoneParts(t, tz);
  if (Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi, p.s) === wall) return t;
  return Math.max(guess, t);
}

/** True when `tz` is an IANA zone this browser knows. */
export function validZone(tz: string) {
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz });
    return !!tz;
  } catch {
    return false;
  }
}

const labelFmt = new Map<string, Intl.DateTimeFormat>();
function fmt(tz: string, weekday: boolean) {
  const k = `${tz}|${weekday}`;
  let f = labelFmt.get(k);
  if (!f) {
    f = new Intl.DateTimeFormat("en-GB", {
      timeZone: tz,
      weekday: weekday ? "short" : undefined,
      day: "numeric",
      month: "short",
      year: "numeric",
    });
    labelFmt.set(k, f);
  }
  return f;
}

/** "Sun 8 Mar 2026" for an instant in a zone. */
export function dayLabel(ms: number, tz: string) {
  return fmt(tz, true).format(new Date(ms)).replace(",", "");
}

/** "8 Mar 2026" for an instant in a zone. */
export function dateLabel(ms: number, tz: string) {
  return fmt(tz, false).format(new Date(ms));
}

/** A length of time in words: "47 m", "5 h 47 m", "1 day", "3 days 4 h". */
export function duration(ms: number) {
  const total = Math.max(0, Math.round(ms / 60000));
  const d = Math.floor(total / 1440);
  const h = Math.floor((total % 1440) / 60);
  const m = total % 60;
  if (d) return `${d} ${d === 1 ? "day" : "days"}${h ? ` ${h} h` : ""}`;
  if (h) return `${h} h${m ? ` ${m} m` : ""}`;
  return `${m} m`;
}

// ---------------------------------------------------------------- rows

function bucketKey(m: RowMessage, ms: number, opts: RowOptions) {
  switch (opts.grouping) {
    case "strict":
      return `s:${m.id}`;
    case "minute":
      return `m:${Math.floor(ms / 60000)}`;
    case "hour": {
      // Local hour, with the offset so the repeated hour of a fall-back night stays two rows.
      const off = zoneParts(ms, opts.tz).offset;
      return `h:${Math.floor((ms + off * 60000) / 3600000)}:${off}`;
    }
    case "day":
      return `d:${dayKey(ms, opts.tz)}`;
  }
}

function gutter(first: number, opts: RowOptions) {
  if (opts.grouping === "day") return "";
  if (opts.grouping === "hour") {
    const h = pad(zoneParts(first, opts.tz).h);
    return `${h}:00–${h}:59`;
  }
  return clock(first, opts.tz);
}

/** "15:02", or "9 Mar 2026 15:02" when the time is on another day than `from`. */
function untilLabel(next: number, from: number, tz: string) {
  const t = clock(next, tz);
  return dayKey(next, tz) === dayKey(from, tz) ? t : `${dateLabel(next, tz)} ${t}`;
}

const FOLD_WORDS = { excluded: "Excluded", not_included: "Not included" } as const;

/** "Excluded · Holiday · 13 Oct 2024 10:01 – 14 Oct 2024 00:00 · 4 messages" in the display zone. */
export function foldLabel(f: RowFold, tz: string) {
  const at = (iso: string) => `${dateLabel(Date.parse(iso), tz)} ${clock(Date.parse(iso), tz)}`;
  const when = f.start && f.end ? `${at(f.start)} – ${at(f.end)}` : f.end ? `before ${at(f.end)}` : f.start ? `from ${at(f.start)}` : "";
  const total = f.counts.reduce((a, b) => a + b, 0);
  return [FOLD_WORDS[f.status], f.name, when, `${total} ${total === 1 ? "message" : "messages"} out of scope`]
    .filter(Boolean).join(" · ");
}

const SAME: Record<Grouping, MessageRow<unknown>["same"]> = { strict: null, minute: "minute", hour: "hour", day: "day" };

/**
 * Builds the shared rows for `messages` (already in (at, col, seq) order, as the server sends
 * them). Rows: day dividers (display zone), one divider for a pause in every chat longer than
 * the threshold, and message rows whose cells hold each column's messages (export order) or the
 * empty band that column is in.
 */
export function buildRows<M extends RowMessage>(messages: M[], columns: RowColumn[], opts: RowOptions): Row<M>[] {
  const n = columns.length;
  const pos = new Map(columns.map((c, i) => [c.col, i]));
  const cover = columns.map((c) => ({
    start: c.coverage_start ? Date.parse(c.coverage_start) : null,
    end: c.coverage_end ? Date.parse(c.coverage_end) : null,
  }));

  // Group consecutive messages into rows.
  const groups: { key: string; first: number; last: number; items: M[] }[] = [];
  for (const m of messages) {
    if (!pos.has(m.col)) continue;
    const ms = Date.parse(m.at);
    if (Number.isNaN(ms)) continue;
    const key = bucketKey(m, ms, opts);
    const g = groups[groups.length - 1];
    if (g && g.key === key) {
      g.items.push(m);
      g.last = ms;
    } else groups.push({ key, first: ms, last: ms, items: [m] });
  }

  // Per column: its messages in order, and a pointer to the next one not yet placed.
  const perCol: M[][] = columns.map(() => []);
  for (const g of groups) for (const m of g.items) perCol[pos.get(m.col)!].push(m);
  const nextIdx = new Array<number>(n).fill(0);
  const bands = new Map<string, Band>();

  function band(c: number, g: { first: number; last: number }): { band: Band; first: boolean } {
    const { start, end } = cover[c];
    const prev = nextIdx[c] > 0 ? perCol[c][nextIdx[c] - 1] : undefined;
    const next = perCol[c][nextIdx[c]];
    // At the same instant as the column's first (last) message but in another row: still outside.
    const beforeFirst = start != null && (g.last < start || (!prev && next != null && Date.parse(next.at) <= start));
    const afterLast = end != null && (g.first > end || (!next && prev != null && Date.parse(prev.at) >= end));
    let id: string;
    let make: () => Band;
    if (start == null || end == null || beforeFirst || afterLast) {
      const side = beforeFirst ? "before" : "after";
      id = start == null ? `${c}:outside` : `${c}:${side}`;
      make = () => ({
        id,
        col: c,
        kind: "outside",
        side,
        until: null,
        label:
          start == null || end == null
            ? "outside this export (no dated messages)"
            : side === "before"
              ? `outside this export (starts ${dateLabel(start, opts.tz)})`
              : `outside this export (ended ${dateLabel(end, opts.tz)})`,
      });
    } else {
      id =`${c}:gap:${prev?.id ?? "?"}:${next?.id ?? "?"}`;
      make = () => {
        if (!next) return { id, col: c, kind: "none", until: null, label: "no messages (later ones load as you scroll)" };
        const to = Date.parse(next.at);
        const from = prev ? Date.parse(prev.at) : g.first;
        const len = prev ? ` (${duration(to - from)})` : "";
        return { id, col: c, kind: "none", until: next.at, label: `no messages until ${untilLabel(to, from, opts.tz)}${len}` };
      };
    }
    const seen = bands.get(id);
    if (seen) return { band: seen, first: false };
    const b = make();
    bands.set(id, b);
    return { band: b, first: true };
  }

  const rows: Row<M>[] = [];
  const gapMs = opts.gapMinutes * 60000;
  let prevDay: string | null = null;
  let prevLast: number | null = null;
  // Folds in time order, each placed once, before the first row at or after its start. One at the very start (or
  // end) of what is loaded is placed only when nothing more loads on that side; otherwise it comes with that page.
  const folds = [...(opts.folds ?? [])]
    .map((f) => ({ f, at: f.start ? Date.parse(f.start) : -Infinity }))
    .sort((a, b) => a.at - b.at);
  let nextFold = 0;
  const placeFolds = (until: number) => {
    let placed = false;
    while (nextFold < folds.length && folds[nextFold].at <= until) {
      const { f } = folds[nextFold++];
      if (prevLast == null && opts.hasBefore) continue;
      rows.push({ kind: "scope", key: `f:${f.key}`, fold: f, label: foldLabel(f, opts.tz), bands: [] });
      placed = true;
    }
    return placed;
  };
  for (const g of groups) {
    const folded = placeFolds(g.first);
    if (!folded && prevLast != null && g.first - prevLast > gapMs) {
      rows.push({
        kind: "silence",
        key: `g:${g.key}`,
        from: new Date(prevLast).toISOString(),
        to: new Date(g.first).toISOString(),
        label: `${duration(g.first - prevLast)} with no messages in any chat`,
        bands: [],
      });
    }
    const day = dayKey(g.first, opts.tz);
    if (day !== prevDay) {
      rows.push({ kind: "day", key: `d:${day}:${g.key}`, day, label: dayLabel(g.first, opts.tz), bands: [] });
      prevDay = day;
    }
    const byCol: M[][] = columns.map(() => []);
    for (const m of g.items) byCol[pos.get(m.col)!].push(m);
    for (const list of byCol) list.sort((a, b) => a.seq - b.seq);
    const cells: Cell<M>[] = byCol.map((list, c) => {
      if (list.length) return { kind: "msgs", messages: list };
      const b = band(c, g);
      return { kind: b.band.kind, band: b.band, first: b.first };
    });
    for (let c = 0; c < n; c++) nextIdx[c] += byCol[c].length;
    const filled = byCol.filter((l) => l.length).length;
    rows.push({
      kind: "msgs",
      key: g.key,
      first: g.first,
      last: g.last,
      time: gutter(g.first, opts),
      cells,
      same: filled > 1 ? SAME[opts.grouping] : null,
      bands: cells.map((cell) => (cell.kind === "msgs" ? null : cell.band)),
    });
    prevLast = g.last;
  }
  if (!opts.hasAfter && (groups.length || !opts.hasBefore)) placeFolds(Infinity);

  // Divider rows sit inside whatever band surrounds them: the one before (it runs until its
  // column's next message), else the one after.
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (r.kind === "msgs") continue;
    let before: Row<M> | undefined;
    for (let j = i - 1; j >= 0 && !before; j--) if (rows[j].kind === "msgs") before = rows[j];
    let after: Row<M> | undefined;
    for (let j = i + 1; j < rows.length && !after; j++) if (rows[j].kind === "msgs") after = rows[j];
    r.bands = columns.map((_, c) => before?.bands[c] ?? after?.bands[c] ?? null);
  }
  return rows;
}

/** Message id -> index of the row holding it. */
export function messageIndex<M extends RowMessage>(rows: Row<M>[]) {
  const map = new Map<string, number>();
  rows.forEach((r, i) => {
    if (r.kind === "msgs") for (const cell of r.cells) if (cell.kind === "msgs") for (const m of cell.messages) map.set(m.id, i);
  });
  return map;
}

/** Index of the first message row at or after an instant (rows.length when none). */
export function rowAtOrAfter<M>(rows: Row<M>[], ms: number) {
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (r.kind === "msgs" && r.last >= ms) return i;
  }
  return rows.length;
}

/** Keep the exact selected instant. An edited wall time may occur twice or be skipped. */
export function sliceBounds(value: string, tz: string, initial: string, end: boolean) {
  const original = Date.parse(initial);
  const wall = (ms: number) => dayKey(ms, tz) + "T" + clock(ms, tz, value.length > 16);
  if (wall(original) === value) return [original];
  const guess = zonedToUtc(value, tz);
  if (guess == null) return [];
  const offset = zoneParts(guess, tz).offset;
  const choices = new Set([guess]);
  for (const delta of [-86400000, 86400000]) {
    choices.add(guess + (offset - zoneParts(guess + delta, tz).offset) * 60000);
  }
  return [...choices].filter(ms => wall(ms) === value).sort((a, b) => a - b)
    .map(ms => ms + (end ? (value.length <= 16 ? 59999 : 999) : 0));
}
