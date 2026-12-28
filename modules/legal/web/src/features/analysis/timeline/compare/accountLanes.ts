// Lanes that show what one person said, and the marks between them. Pure functions; no React.

import { isDifference, type SideMarks } from "@caseorg/core-web/features/chronology/accountMarkWords.ts";
import type { LaneEvent, LaneFilter } from "./compareLanes";

interface Said { id: number; relation: string; party: { id: number; name: string } | null }
export interface SaidEvent extends LaneEvent { accounts: Said[] }
export interface LaneMark extends SideMarks { event: number; party: number; left: number | null; right: number | null }

/** Only the events this lane's person gave an account of. A lane without a person keeps every event. */
export const saidEvents = <E extends SaidEvent>(lane: LaneFilter, events: E[]): E[] =>
  lane.account ? events.filter((e) => e.accounts.some((a) => a.party?.id === lane.account)) : events;

export const accountsOf = <E extends SaidEvent>(lane: LaneFilter, event: E): E["accounts"] =>
  event.accounts.filter((a) => a.party?.id === lane.account) as E["accounts"];

/** Who to compare: lane 1's person first, then the others once each. Empty when there is nothing to compare. */
export function comparedPeople(lanes: LaneFilter[]): number[] {
  const base = lanes[0]?.account;
  if (!base) return [];
  const all = [...new Set(lanes.map((l) => l.account).filter((id): id is number => !!id))];
  return all.length > 1 ? all : [];
}

export function marksUrl(code: string, people: number[]): string {
  const q = new URLSearchParams();
  people.forEach((id) => q.append("party", String(id)));
  q.set("marks", people.join(","));
  return `proceedings/${encodeURIComponent(code)}/chronology?${q}`;
}

export function marksByEvent<M extends LaneMark>(marks: M[]): Map<number, M[]> {
  const out = new Map<number, M[]>();
  for (const m of marks) out.set(m.event, [...(out.get(m.event) ?? []), m]);
  return out;
}

/** The one person with an account of this event, when the others have none that can be opened here. */
export function onlyPerson(marks: LaneMark[], people: number[]): number | null {
  const [base, ...others] = people;
  const has = new Set<number>();
  for (const m of marks) {
    if (m.only !== "right") has.add(base);
    if (m.only !== "left") has.add(m.party);
  }
  return has.size === 1 && others.length ? [...has][0] : null;
}

/** Whether this row stays under "Only show differences": a computed difference, or a version a person marked competing. */
export const rowDiffers = (marks: LaneMark[], said: Said[]) =>
  marks.some(isDifference) || said.some((a) => a.relation === "competing");

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

/** "7 events · 2 different dates · 1 only on one side", counted from the rows on screen. */
export function markCounts(rows: { id: number }[], marks: Map<number, LaneMark[]>, people: number[]): string {
  const of = (test: (m: LaneMark) => boolean) => rows.filter((r) => marks.get(r.id)?.some(test)).length;
  const times = of((m) => m.date === "different_time");
  return [
    plural(rows.length, "event", "events"),
    plural(of((m) => m.date === "different_date"), "different date", "different dates"),
    times ? plural(times, "different time", "different times") : "",
    `${rows.filter((r) => onlyPerson(marks.get(r.id) ?? [], people)).length.toLocaleString("en")} only on one side`,
  ].filter(Boolean).join(" · ");
}
