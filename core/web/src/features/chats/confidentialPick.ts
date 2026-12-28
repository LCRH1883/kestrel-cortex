/**
 * Confidential sections in what you chose to file from a private import. Confidential is privileged: its messages go
 * into evidence only when their section is ticked in the filing dialog (the server checks and logs each tick). A
 * section counts when any of its messages lies between the first and last chosen message, or anywhere for the full
 * log; only those of its messages go in. Ignored never does. Pure: runs under `node --test`.
 */

export interface PickSection {
  id: number;
  status: "ignore" | "confidential";
  label: string;
  ranges: [number, number][];
}

export interface Tickable {
  id: number;
  label: string;
  /** Its messages inside the chosen stretch, ascending. */
  seqs: number[];
}

export function tickable(sections: readonly PickSection[], base: readonly number[], full: boolean): Tickable[] {
  if (!base.length && !full) return [];
  const lo = full ? -Infinity : Math.min(...base);
  const hi = full ? Infinity : Math.max(...base);
  const out: Tickable[] = [];
  for (const s of sections) {
    if (s.status !== "confidential") continue;
    const seqs: number[] = [];
    for (const [a, b] of s.ranges) for (let seq = Math.max(a, lo); seq <= Math.min(b, hi); seq++) seqs.push(seq);
    if (seqs.length) out.push({ id: s.id, label: s.label, seqs });
  }
  return out;
}

/** The messages to send: the chosen ones and those of each ticked section in the stretch, ascending. */
export function withTicked(base: readonly number[], ticks: readonly Tickable[], include: readonly number[]): number[] {
  const all = new Set(base);
  for (const t of ticks) if (include.includes(t.id)) for (const seq of t.seqs) all.add(seq);
  return [...all].sort((a, b) => a - b);
}
