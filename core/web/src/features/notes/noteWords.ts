/** Pure helpers for notes: their dates, views, filters, titles and the note window's place. Tested with node --test. */
import type { NoteLink, NoteRow } from "./notesApi";

/** The date and time a note carries: the one the writer set, else when it was written. */
export const noteDate = (n: Pick<NoteRow, "noted_at" | "created_at">) => n.noted_at ?? n.created_at;

export type NoteView = "all" | "archived";
export const NOTE_VIEWS: { key: NoteView; label: string }[] = [
  { key: "all", label: "All notes" },
  { key: "archived", label: "Archived" },
];
export const isView = (v: string | null): v is NoteView => NOTE_VIEWS.some((x) => x.key === v);

export function inView<T extends Pick<NoteRow, "archived_at">>(rows: readonly T[], view: NoteView): T[] {
  return rows.filter((n) => !!n.archived_at === (view === "archived"));
}

/** The filter value for notes linked to nothing. */
export const UNLINKED = "none";

/** What the notes are linked to, for "+ Filter": each group with how many notes it would show. */
export function linkGroups(rows: readonly Pick<NoteRow, "links">[]): { value: string; label: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const n of rows) for (const g of new Set(n.links.map((l) => l.group))) counts.set(g, (counts.get(g) ?? 0) + 1);
  const groups = [...counts].map(([g, count]) => ({ value: g, label: g, count })).sort((a, b) => a.label.localeCompare(b.label));
  const none = rows.filter((n) => !n.links.length).length;
  return none ? [...groups, { value: UNLINKED, label: "Nothing", count: none }] : groups;
}

export function linkedToAny<T extends Pick<NoteRow, "links">>(rows: readonly T[], groups: readonly string[]): T[] {
  return groups.length ? rows.filter((n) => (n.links.length ? n.links.some((l) => groups.includes(l.group)) : groups.includes(UNLINKED))) : [...rows];
}

/** A record's short name: its reference and title, once each. */
export const linkName = (l: Pick<NoteLink, "reference" | "title">) =>
  l.reference && l.reference !== l.title ? `${l.reference} ${l.title}` : l.title;

export function sameLinks(links: readonly NoteLink[], key: string): boolean {
  return links.some((l) => l.key === key);
}

/**
 * The text to show under a note's title. Notes made from sources used to start with their title as a heading, which
 * showed it twice. Only that exact first line goes, and the saved note changes only when the person next edits it.
 */
export function withoutTitle<T extends { title: string; content: string }>(note: T): T {
  const [first, ...rest] = note.content.split("\n");
  if (!note.title.trim() || first.trim() !== `# ${note.title.trim()}`) return note;
  return { ...note, content: rest.join("\n").replace(/^\s*\n/, "") };
}

/** A title for a note left without one: its first words. */
export function titleFrom(text: string): string {
  for (const line of text.split("\n")) {
    const words = line
      .replace(/^\s{0,3}(#{1,6}\s+|>\s?|[-*+]\s+(\[[ xX]\]\s+)?|\d+[.)]\s+)+/, "")
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/<[^>]+>|\*\*|__|~~|==|`/g, "")
      .replace(/\\(?=[^\w\s])/g, "")
      .trim();
    if (!/[\p{L}\p{N}]/u.test(words)) continue;
    if (words.length <= 80) return words;
    const cut = words.slice(0, 80);
    return `${cut.includes(" ") ? cut.slice(0, cut.lastIndexOf(" ")) : cut}…`;
  }
  return "";
}

const two = (n: number) => String(n).padStart(2, "0");
/** Wall-clock parts as a date-and-time field takes them: "2026-03-03T09:30". */
export function wallInput(p: { y: number; mo: number; d: number; h: number; mi: number } | null): string {
  return p ? `${String(p.y).padStart(4, "0")}-${two(p.mo)}-${two(p.d)}T${two(p.h)}:${two(p.mi)}` : "";
}
