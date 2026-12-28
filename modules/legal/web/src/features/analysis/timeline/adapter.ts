// Pure helpers turning the timeline API response into what the canvas, lists and table draw.
// Placement always comes from the API (start/end/display); nothing here computes a day for a month, year or
// unknown date.

import { dateText } from "@caseorg/core-web/features/chronology/eventDates.ts";
import type { Dimension, TimelineItem, TimelineLink, TimelineResponse } from "./api";

/** Text tag for an uncertain date ("month", "year", "between"); state is never shown by hatching alone. */
export function uncertainTag(item: TimelineItem): string | null {
  if (item.range_meaning === "between") return "between";
  if (item.precision === "month") return "month";
  if (item.precision === "year") return "year";
  if (item.precision === "unknown") return "undated";
  return item.uncertain ? "approximate" : null;
}

/** Account relation tags (shown first on account items); the table omits them from its date notes column. */
export function isRelationTag(item: TimelineItem, tag: string, i: number): boolean {
  return item.type === "account" && i === 0 && !!tag;
}

/** Every plain-text marker an item carries, in display order. */
export function itemTags(item: TimelineItem, dimension: Dimension = "occurrence"): string[] {
  const tags: string[] = [];
  if (item.type === "account") tags.push(item.relation_label || (dimension === "occurrence" ? "Later account" : "Statement"));
  const u = uncertainTag(item);
  if (u) tags.push(u);
  if (item.disputed) {
    if (item.competing_count > 0) tags.push("Disputed · competing version");
    if (item.date_conflict || item.date_conflict_count) tags.push("Disputed · incompatible dates");
    if (!item.competing_count && !item.date_conflict && !item.date_conflict_count) tags.push("Disputed");
  }
  return tags;
}

/** One line describing when the item is placed, with original wording and timezone where recorded. */
export function whenText(item: TimelineItem): string {
  const parts = [dateText(item.date_label) || "Undated"];
  if (item.date_text && item.date_text !== item.date_label) parts.push(`source says “${item.date_text}”`);
  return parts.join(" · ");
}

export function reportedDateText(item: TimelineItem): string | null {
  const reported = item.account_date;
  if (!reported) return null;
  if (reported.precision === "unknown" && reported.date_text) return `Source says “${reported.date_text}” · exact date unknown`;
  if (reported.date_text && reported.date_text !== reported.date_label) {
    return `${dateText(reported.date_label)} · source says “${reported.date_text}”`;
  }
  return dateText(reported.date_label);
}

export function describesText(item: TimelineItem): string | null {
  if (!item.describes) return null;
  const reported = reportedDateText(item);
  return reported ? `Reported occurrence: ${reported}` : `Describes ${dateText(item.describes.date_label) || "an undated"} event`;
}

/** Item ids linked to each item: later-account links from the response plus each account's described event. */
export function linkIndex(links: TimelineLink[], items: TimelineItem[]): Map<string, Set<string>> {
  const idx = new Map<string, Set<string>>();
  const add = (a: string, b: string) => {
    if (!idx.has(a)) idx.set(a, new Set());
    idx.get(a)!.add(b);
  };
  for (const l of links) {
    if (l.kind === "relation") continue; // recorded relations are listed in the event's details, not highlighted
    add(l.from, l.to);
    add(l.to, l.from);
  }
  for (const it of items) {
    if (it.type === "account" && it.describes) {
      add(it.id, `event:${it.describes.event_id}`);
      add(`event:${it.describes.event_id}`, it.id);
    }
  }
  return idx;
}

export interface Split {
  /** Drawn on the canvas (have a start). */
  placed: TimelineItem[];
  earlier: TimelineItem[];
  later: TimelineItem[];
  /** Context undated plus any item that arrived without a position: never dropped. */
  undated: TimelineItem[];
  /** Every item by id, drawn or in a context list. */
  byId: Map<string, TimelineItem>;
}

export function splitResponse(data: TimelineResponse | undefined): Split {
  const placed: TimelineItem[] = [];
  const undated: TimelineItem[] = [...(data?.context?.undated ?? [])];
  for (const it of data?.items ?? []) {
    if (it.start && it.precision !== "unknown") placed.push(it);
    else if (!undated.some((u) => u.id === it.id)) undated.push(it);
  }
  const earlier = data?.context?.earlier ?? [];
  const later = data?.context?.later ?? [];
  const byId = new Map<string, TimelineItem>();
  for (const it of [...placed, ...earlier, ...later, ...undated]) if (!byId.has(it.id)) byId.set(it.id, it);
  return { placed, earlier, later, undated, byId };
}

/**
 * Dates for the events-per-month graph: events inside the window and those just outside it, so after a drag
 * every month of the full range stays on the graph (the window is marked) and a second drag can widen it.
 */
export function graphDates(split: Split): string[] {
  return [...split.earlier, ...split.placed, ...split.later]
    .filter((it) => it.type === "event" && !!it.start)
    .map((it) => it.start as string);
}

/** The item a URL selection (?event=, optional ?account=) points at. */
export function selectedItemId(event?: number, account?: number): string | undefined {
  if (account) return `account:${account}`;
  if (event) return `event:${event}`;
  return undefined;
}

/** Calendar date (YYYY-MM-DD) of a Date in local time, for the window keys. */
export function isoDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Local midnight of an ISO date (vis-timeline and moment read ISO dates as local time too). */
export function localDate(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}
