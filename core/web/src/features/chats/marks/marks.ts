import type { SeqMarks, SeqRange } from "../notes/api";

/** One "not for court" mark on a run of messages, as the reading shown has it. */
export interface CourtMark {
  id: number;
  anchor_id: number | null;
  /** Blank: named by its messages. Shown in the chat timeline list. */
  name: string;
  reason: string;
  created_by: string | null;
  created_at: string;
  /** Where it was set: the reading and the message numbers then. */
  marked_in: { generation: number; from_seq: number; to_seq: number; messages: number };
  /** Where its messages are in the reading shown, as [first, last] runs. Empty when none is in this reading. */
  runs: [number, number][];
  found: number;
}

export interface CourtMarkLogEntry {
  id: number;
  mark: number;
  action: "set" | "renamed" | "removed";
  action_label: string;
  name: string;
  reason: string;
  by: string | null;
  at: string;
  from_seq: number;
  to_seq: number;
  generation: number;
}

export interface ChatCourtMarks {
  generation: number | null;
  label: string;
  marks: CourtMark[];
  /** Every marked message's number in the reading shown. */
  seqs: number[];
  log: CourtMarkLogEntry[];
}

/** The marks with at least one message in the run. */
export function marksIn(data: ChatCourtMarks | undefined, r: SeqRange): CourtMark[] {
  return (data?.marks ?? []).filter((m) => m.runs.some(([a, b]) => a <= r.to && b >= r.from));
}

/** How many messages of the run are marked. */
export function markedCount(data: ChatCourtMarks | undefined, r: SeqRange): number {
  return (data?.seqs ?? []).filter((s) => s >= r.from && s <= r.to).length;
}

/** The note markers per message with the marks added (`court`: ids of the marks on that message). */
export function withCourtMarks(base: Map<number, SeqMarks>, data: ChatCourtMarks | undefined): Map<number, SeqMarks> {
  if (!data?.marks.length) return base;
  const out = new Map(base);
  for (const m of data.marks)
    for (const [a, b] of m.runs)
      for (let s = a; s <= b; s++) {
        const cur = out.get(s) ?? { notes: 0, uses: 0, events: 0, tags: [] };
        out.set(s, { ...cur, court: [...(cur.court ?? []), m.id] });
      }
  return out;
}

/** "messages 4–6" / "message 9, messages 12–14" for a mark's runs. */
export function runsLabel(runs: [number, number][]): string {
  if (!runs.length) return "not in this reading";
  return runs.map(([a, b]) => (a === b ? `message ${a}` : `messages ${a}–${b}`)).join(", ");
}
