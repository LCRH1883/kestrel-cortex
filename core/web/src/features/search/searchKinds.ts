/**
 * The search screen's Type menu and headings: the server's many result kinds gathered under the app's place names, so a
 * person picks "Claims & proof" rather than "Propositions", "Reasoning steps" and "Search terms" one by one.
 * Pure, so it can be tested without a browser.
 */
export interface KindGroup {
  key: string;
  label: string;
  kinds: string[];
}

/** Kinds the server can narrow to one place: a letter is stored like evidence, but belongs under Correspondence. */
const SPLIT_KINDS = ["evidence_passage", "evidence_item"];

/** A result's kind with its place, as the server takes it back: "evidence_passage.correspondence". */
export function placedKind(row: { kind: string; area?: string }): string {
  if (!SPLIT_KINDS.includes(row.kind)) return row.kind;
  return `${row.kind}.${row.area === "correspondence" ? "correspondence" : "evidence"}`;
}

/** The server's counts per kind, with passages and files counted under the place they belong to. */
export function placedCounts(counts: Counts, inPlaces: Counts = {}): Counts {
  const out = { ...counts };
  for (const kind of SPLIT_KINDS) {
    const all = out[kind];
    delete out[kind];
    if (all === undefined) continue;
    const letters = inPlaces[`${kind}.correspondence`] ?? 0;
    out[`${kind}.correspondence`] = letters;
    out[`${kind}.evidence`] = all - letters;
  }
  return out;
}

type Counts = Partial<Record<string, number>>;

export const KIND_GROUPS: KindGroup[] = [
  { key: "evidence", label: "Evidence", kinds: ["evidence_passage.evidence", "evidence_item.evidence", "approved_snippet"] },
  { key: "chats", label: "Chats", kinds: ["chat_transcript"] },
  { key: "correspondence", label: "Correspondence", kinds: ["correspondence", "evidence_passage.correspondence", "evidence_item.correspondence"] },
  { key: "chronology", label: "Chronology", kinds: ["chronology", "event"] },
  { key: "claims", label: "Claims & proof", kinds: ["claim", "proposition", "inference", "argument", "incident", "analysis_term"] },
  { key: "court", label: "Court documents", kinds: ["pleading_paragraph", "case_document", "application"] },
  { key: "law", label: "Law", kinds: ["authority", "legislation"] },
  { key: "drafts", label: "Drafts & binders", kinds: ["draft", "binder_location"] },
  { key: "tasks", label: "Tasks", kinds: ["task"] },
  { key: "case", label: "Case details", kinds: ["proceeding"] },
];

/** Only similar-spelling search and the person: filter find people. */
const PEOPLE: KindGroup = { key: "people", label: "People", kinds: ["person"] };

export interface KindRow extends KindGroup {
  count: number;
  checked: boolean;
}

/**
 * The rows to show: every group, then any kind the server returned (or the address names) that no group holds,
 * as a row of its own. A row is ticked when all its kinds are in `selected`.
 */
export function kindRows(
  counts: Counts,
  selected: string[],
  label: (kind: string) => string,
  withPeople = false,
): KindRow[] {
  const groups = [...KIND_GROUPS, ...(withPeople ? [PEOPLE] : [])];
  const grouped = new Set([...SPLIT_KINDS, ...[...KIND_GROUPS, PEOPLE].flatMap((g) => g.kinds)]);
  const loose = [...new Set([...Object.keys(counts), ...selected])].filter((k) => !grouped.has(k));
  const all = [...groups, ...loose.map((k) => ({ key: k, label: label(k), kinds: [k] }))];
  return all.map((g) => ({
    ...g,
    count: g.kinds.reduce((n, k) => n + (counts[k] ?? 0), 0),
    checked: g.kinds.every((k) => selected.includes(k)),
  }));
}

/** The kinds after ticking or unticking one row. */
export function toggleKinds(selected: string[], row: KindGroup, on: boolean): string[] {
  if (on) return [...new Set([...selected, ...row.kinds])];
  return selected.filter((k) => !row.kinds.includes(k));
}

/** One headed group of results: a place in the app, or null for one explicitly sorted list. */
export interface ResultGroup<T> {
  place: KindGroup | null;
  rows: T[];
}

/**
 * Results under one heading per place in the app, best match first: a place comes where its best result comes. An
 * explicit sort spans every kind on this page, so it has no headings.
 */
export function resultGroups<T extends { kind: string; area?: string }>(
  rows: T[],
  sorted: boolean,
  label: (kind: string) => string = (kind) => kind,
): ResultGroup<T>[] {
  if (sorted) return rows.length ? [{ place: null, rows }] : [];
  const groups = new Map<string, ResultGroup<T>>();
  for (const row of rows) {
    const place = [...KIND_GROUPS, PEOPLE].find((g) => g.kinds.includes(placedKind(row))) ?? { key: row.kind, label: label(row.kind), kinds: [row.kind] };
    const group = groups.get(place.key);
    if (group) group.rows.push(row);
    else groups.set(place.key, { place, rows: [row] });
  }
  return Array.from(groups.values());
}

/** The Type menu's current choice: "" for everything, a place's key, or "several" for any other mix in the address. */
export function chosenPlace(selected: string[], rows: KindRow[]): string {
  if (!selected.length) return "";
  return rows.find((r) => r.checked && r.kinds.length === selected.length)?.key ?? "several";
}

/** The words marked in a result's excerpt, marked again in its whole passage. Ranges count whole characters. */
export function foundAgain(text: string, excerpt: string, highlights: [number, number][]): [number, number][] {
  const chars = Array.from(excerpt);
  const words = [...new Set(highlights.map(([s, e]) => chars.slice(s, e).join("").trim()).filter(Boolean))];
  if (!words.length) return [];
  const longestFirst = words.sort((a, b) => b.length - a.length).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return [...text.matchAll(new RegExp(longestFirst.join("|"), "gi"))].map((m) => {
    const from = Array.from(text.slice(0, m.index)).length;
    return [from, from + Array.from(m[0]).length];
  });
}
