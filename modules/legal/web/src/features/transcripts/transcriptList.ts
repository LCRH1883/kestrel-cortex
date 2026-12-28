/**
 * The transcripts list: view tabs, their counts, the "+ Filter" options and the rows a view shows. Pure, so node --test
 * runs it. Address keys: ?view=check|no_witness&q=…&witness=<id or "none">&year=2024
 * &excerpts=has|none.
 */

export interface ListedTranscript {
  id: number;
  label: string;
  title: string;
  evidence_label: string;
  witness: { id: number; name: string } | null;
  taken_on: string | null;
  unexplained: number;
}

/** Excerpts for court by transcript id; a transcript with none has no entry. */
export type ExcerptCounts = Record<string, { ours: number; theirs: number }>;

export function excerptTotal(counts: ExcerptCounts, id: number): number {
  const c = counts[id];
  return c ? c.ours + c.theirs : 0;
}

/** "5 ours, 1 theirs", only when the other side has some. */
export function excerptSplit(counts: ExcerptCounts, id: number): string {
  const c = counts[id];
  return c?.theirs ? `${c.ours} ours, ${c.theirs} theirs` : "";
}

export type TranscriptView = "all" | "check" | "no_witness";

export const TRANSCRIPT_VIEWS: { key: TranscriptView; label: string; title: string }[] = [
  { key: "all", label: "All", title: "Every transcript in this case" },
  { key: "check", label: "Lines to check", title: "Lines the layout check could not place on a page and line" },
  { key: "no_witness", label: "No witness named", title: "Transcripts without a witness" },
];

export function transcriptView(value: string | null): TranscriptView {
  return TRANSCRIPT_VIEWS.some((v) => v.key === value) ? (value as TranscriptView) : "all";
}

export function inView(t: ListedTranscript, view: TranscriptView): boolean {
  if (view === "check") return t.unexplained > 0;
  if (view === "no_witness") return !t.witness;
  return true;
}

/** Rows each tab would show, over the whole case (filters do not change tab counts). */
export function viewCounts(rows: readonly ListedTranscript[]): Record<TranscriptView, number> {
  return {
    all: rows.length,
    check: rows.filter((t) => inView(t, "check")).length,
    no_witness: rows.filter((t) => inView(t, "no_witness")).length,
  };
}

export interface TranscriptFilter {
  view: TranscriptView;
  q: string;
  /** Witness id, or "none" for no witness. */
  witness: string;
  year: string;
  /** "has", "none" or "". Needs the counts: without them it leaves every row in. */
  excerpts?: string;
}

const witnessKey = (t: ListedTranscript) => (t.witness ? String(t.witness.id) : "none");
const yearOf = (t: ListedTranscript) => (t.taken_on ?? "").slice(0, 4);

export function filterTranscripts<T extends ListedTranscript>(rows: readonly T[], f: TranscriptFilter, counts?: ExcerptCounts): T[] {
  const q = f.q.trim().toLocaleLowerCase();
  return rows.filter((t) =>
    inView(t, f.view) &&
    (!f.witness || witnessKey(t) === f.witness) &&
    (!f.year || yearOf(t) === f.year) &&
    (!f.excerpts || !counts || excerptTotal(counts, t.id) > 0 === (f.excerpts === "has")) &&
    (!q || [t.label, t.title, t.evidence_label, t.witness?.name ?? ""].some((s) => s.toLocaleLowerCase().includes(q))));
}

/** "+ Filter" options with counts over the rows in view: witnesses by name (then "No witness named"), years newest first,
 * and with or without excerpts once they are counted. */
export function transcriptFacets(rows: readonly ListedTranscript[], counts?: ExcerptCounts) {
  const having = counts ? rows.filter((t) => excerptTotal(counts, t.id) > 0).length : 0;
  const witnesses = new Map<string, { label: string; count: number }>();
  const years = new Map<string, number>();
  for (const t of rows) {
    const key = witnessKey(t);
    const w = witnesses.get(key) ?? { label: t.witness?.name ?? "No witness named", count: 0 };
    witnesses.set(key, { ...w, count: w.count + 1 });
    const y = yearOf(t);
    if (y) years.set(y, (years.get(y) ?? 0) + 1);
  }
  return {
    witness: [...witnesses].map(([value, w]) => ({ value, label: w.label, count: w.count }))
      .sort((a, b) => Number(a.value === "none") - Number(b.value === "none") || a.label.localeCompare(b.label)),
    year: [...years].sort(([a], [b]) => b.localeCompare(a)).map(([value, count]) => ({ value, label: value, count })),
    excerpts: counts ? [
      { value: "has", label: "Has excerpts", count: having },
      { value: "none", label: "None yet", count: rows.length - having },
    ] : [],
  };
}
