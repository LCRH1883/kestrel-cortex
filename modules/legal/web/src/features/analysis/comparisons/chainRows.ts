// Two source chains as one list of rows. Which events belong together comes from the server, from records only.

import type { SideMarks } from "@caseorg/core-web/features/chronology/accountMarkWords";

/** One row of GET …/incidents/<id>/source-chain/rows: the event ids of each side and what their records say. */
export interface ChainPair extends SideMarks {
  left: number | null;
  right: number | null;
  because: "same_event" | "alternative" | "shared_passage" | null;
}

export const BECAUSE: Record<NonNullable<ChainPair["because"]>, string> = {
  same_event: "Same event",
  alternative: "Alternative explanation",
  shared_passage: "Shared passage",
};

export const pairCount = (pairs: ChainPair[]) => pairs.filter((p) => p.because).length;

interface Row<C> { left: C | null; right: C | null; pair: ChainPair | null }

/**
 * The server's rows with their events. Without them (they failed to load) every event stands alone and carries no mark.
 * An event the rows do not name, or a row whose event is not in the lists, changed in between: it is shown unmarked.
 */
export function chainRows<C extends { event_id: number }>(left: C[], right: C[], pairs?: ChainPair[]): Row<C>[] {
  const [mine, theirs] = [left, right].map((side) => new Map(side.map((c) => [c.event_id, c])));
  const rows: Row<C>[] = [];
  const [seenLeft, seenRight] = [new Set<number>(), new Set<number>()];
  for (const pair of pairs ?? []) {
    const l = pair.left === null ? null : mine.get(pair.left);
    const r = pair.right === null ? null : theirs.get(pair.right);
    if (l === undefined || r === undefined) continue;
    if (l) seenLeft.add(l.event_id);
    if (r) seenRight.add(r.event_id);
    rows.push({ left: l, right: r, pair });
  }
  for (const c of left) if (!seenLeft.has(c.event_id)) rows.push({ left: c, right: null, pair: null });
  for (const c of right) if (!seenRight.has(c.event_id)) rows.push({ left: null, right: c, pair: null });
  return rows;
}
