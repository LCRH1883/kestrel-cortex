// Chronology › Compare: lanes defined by chronology filters, aligned on one date axis (CF8).
// Pure functions; no React. A lane will later also accept a saved view id (CF1 adds saved views), see `view`.

export type LaneKind = "core" | "context";

export interface LaneFilter {
  claim?: string;
  party?: number;
  /** "What one person said": only events this person gave an account of, shown in their words. */
  account?: number;
  kind?: LaneKind;
  /** A saved chronology view (CF1). Kept in the URL now so lanes survive the merge; not read yet. */
  view?: string;
}

/** The fields of a chronology event the compare view reads (core/web/src/features/chronology/types.ts ChronEvent). */
export interface LaneEvent {
  id: number;
  description: string;
  date_start: string | null;
  date_label: string;
  dated?: boolean;
}

export interface CompareRow<E extends LaneEvent = LaneEvent> {
  id: number;
  date_start: string | null;
  date_label: string;
  /** One cell per lane: the event when that lane has it, else null. */
  cells: (E | null)[];
  /** How many lanes have this event; 2 or more is shown as "= same event". */
  lanes: number;
}

export const MIN_LANES = 2;
export const MAX_LANES = 4;

/** "claim=A1;party=3;account=4;kind=core" ⇄ LaneFilter. Unknown or malformed parts are dropped. */
export function readLane(raw: string): LaneFilter {
  const lane: LaneFilter = {};
  for (const part of raw.split(";")) {
    const [key, ...rest] = part.split("=");
    const value = rest.join("=").trim();
    if (!value) continue;
    if (key === "claim") lane.claim = value.slice(0, 40);
    else if (key === "party" && /^\d+$/.test(value)) lane.party = Number(value);
    else if (key === "account" && /^[1-9]\d*$/.test(value)) lane.account = Number(value);
    else if (key === "kind" && (value === "core" || value === "context")) lane.kind = value;
    else if (key === "view") lane.view = value.slice(0, 80);
  }
  return lane;
}

export function writeLane(lane: LaneFilter): string {
  const parts: string[] = [];
  if (lane.claim) parts.push(`claim=${lane.claim}`);
  if (lane.party) parts.push(`party=${lane.party}`);
  if (lane.account) parts.push(`account=${lane.account}`);
  if (lane.kind) parts.push(`kind=${lane.kind}`);
  if (lane.view) parts.push(`view=${lane.view}`);
  return parts.join(";") || "all";
}

/** Lanes from the URL (`lane=` repeated), padded to two and cut to four. */
export function readLanes(params: URLSearchParams): LaneFilter[] {
  const lanes = params.getAll("lane").slice(0, MAX_LANES).map((raw) => (raw === "all" ? {} : readLane(raw)));
  while (lanes.length < MIN_LANES) lanes.push({});
  return lanes;
}

/** The chronology request for one lane: GET proceedings/<code>/chronology?claim=&party=&kind= */
export function laneUrl(code: string, lane: LaneFilter): string {
  const q = new URLSearchParams();
  if (lane.claim) q.set("claim", lane.claim);
  // The list has no filter for who said it: it narrows to events this person has to do with, and the lane keeps those
  // they gave an account of.
  if (lane.party || lane.account) q.set("party", String(lane.party ?? lane.account));
  if (lane.kind) q.set("kind", lane.kind);
  const s = q.toString();
  return `proceedings/${encodeURIComponent(code)}/chronology${s ? `?${s}` : ""}`;
}

/** A short lane heading from its filters. */
export function laneTitle(lane: LaneFilter, partyName?: (id: number) => string | undefined): string {
  const bits: string[] = [];
  if (lane.account) bits.push(`What ${partyName?.(lane.account) ?? `person ${lane.account}`} said`);
  if (lane.claim) bits.push(lane.claim);
  if (lane.party) bits.push(partyName?.(lane.party) ?? `Party ${lane.party}`);
  if (lane.kind) bits.push(lane.kind === "core" ? "Core events" : "Context");
  return bits.join(" · ") || "All events";
}

function inWindow(date: string | null, from?: string, to?: string): boolean {
  if (!from && !to) return true;
  if (!date) return false;
  const day = date.slice(0, 10);
  return (!from || day >= from) && (!to || day <= to);
}

/**
 * One row per event across all lanes, in date order (undated last, then by id). The same event in several lanes
 * shares one row; `lanes` says in how many. `from`/`to` (YYYY-MM-DD, inclusive) keep only events dated inside.
 */
export function alignLanes<E extends LaneEvent>(lanes: E[][], from?: string, to?: string): CompareRow<E>[] {
  const rows = new Map<number, CompareRow<E>>();
  lanes.forEach((events, i) => {
    for (const e of events) {
      if (!inWindow(e.date_start, from, to)) continue;
      let row = rows.get(e.id);
      if (!row) {
        row = { id: e.id, date_start: e.date_start, date_label: e.date_label, cells: lanes.map(() => null), lanes: 0 };
        rows.set(e.id, row);
      }
      if (!row.cells[i]) {
        row.cells[i] = e;
        row.lanes += 1;
      }
    }
  });
  return [...rows.values()].sort((a, b) => {
    if (a.date_start && b.date_start && a.date_start !== b.date_start) return a.date_start < b.date_start ? -1 : 1;
    if (!a.date_start !== !b.date_start) return a.date_start ? -1 : 1;
    return a.id - b.id;
  });
}

// ------------------------------------------------------------------ date graph (events per month)

export interface MonthBucket {
  /** YYYY-MM */
  month: string;
  count: number;
}

function monthIndex(month: string): number {
  return Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1;
}

function monthAt(index: number): string {
  return `${String(Math.floor(index / 12)).padStart(4, "0")}-${String((index % 12) + 1).padStart(2, "0")}`;
}

/** Events per month, every month from the first to the last (empty months count 0). Undated events are skipped. */
export function monthBuckets(dates: (string | null | undefined)[], maxMonths = 240): MonthBucket[] {
  const counts = new Map<number, number>();
  for (const d of dates) {
    if (!d || !/^\d{4}-\d{2}/.test(d)) continue;
    const i = monthIndex(d);
    counts.set(i, (counts.get(i) ?? 0) + 1);
  }
  if (!counts.size) return [];
  const keys = [...counts.keys()];
  const first = Math.min(...keys);
  const last = Math.min(Math.max(...keys), first + maxMonths - 1);
  const out: MonthBucket[] = [];
  for (let i = first; i <= last; i++) out.push({ month: monthAt(i), count: counts.get(i) ?? 0 });
  return out;
}

/** The date range covered by two months (either order): first day of the earlier, last day of the later. */
export function monthRange(a: string, b: string): { from: string; to: string } {
  const [lo, hi] = monthIndex(a) <= monthIndex(b) ? [a, b] : [b, a];
  const end = monthIndex(hi) + 1;
  const lastDay = new Date(Date.UTC(Math.floor(end / 12), end % 12, 0)).getUTCDate();
  return { from: `${lo}-01`, to: `${hi}-${String(lastDay).padStart(2, "0")}` };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Mar" — with the year when it is January or the first bar ("Jan 2025"). */
export function monthLabel(month: string, withYear = false): string {
  const name = MONTHS[Number(month.slice(5, 7)) - 1] ?? month;
  return withYear || month.endsWith("-01") ? `${name} ${month.slice(0, 4)}` : name;
}
