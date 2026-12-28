/** Choosing and ordering files for one person's binder. Pure functions. */

export interface BinderRow {
  key: string;
  label: string;
  title: string;
  group: string;
  reasons: string[];
  date: string | null;
  precision: string;
  pages: number | null;
  url: string;
  /** Why it may not go to court, or "". It starts unticked. */
  not_for_court: string;
  /** Already cleared for sharing with the court or the other side. */
  cleared: boolean;
  /** Why it can't go into any binder yet, or "", and the words of the link that helps. */
  problem: string;
  fix: string;
}

export type OrderBy = "group" | "date";
export interface Section {
  key: string;
  title: string;
  rows: BinderRow[];
}

/** Rows that start ticked and can be moved. */
export const canGoIn = (r: BinderRow) => !r.problem && !r.not_for_court;

/** The keys in the order the server offered them (by group), or by date with undated files last. */
export function startOrder(rows: BinderRow[], by: OrderBy): string[] {
  const list = rows.filter(canGoIn);
  if (by === "date") {
    list.sort((a, b) => (a.date && b.date ? a.date.localeCompare(b.date) : Number(!a.date) - Number(!b.date)));
  }
  return list.map((r) => r.key);
}

/** `order` after the list was read again: files that are gone drop out, new ones come last. */
export function keepOrder(order: string[], start: string[]): string[] {
  const now = new Set(start), before = new Set(order);
  return [...order.filter((k) => now.has(k)), ...start.filter((k) => !before.has(k))];
}

/** What is shown, in the order the binder will have; the files left out and those that can't go in are last. */
export function sections(rows: BinderRow[], order: string[], by: OrderBy, groups: Record<string, string>): Section[] {
  const at = new Map(rows.map((r) => [r.key, r]));
  const list = order.flatMap((k) => at.get(k) ?? []);
  return [
    ...(by === "date" ? [{ key: "date", title: "By date", rows: list }]
      : Object.entries(groups).map(([key, title]) => ({ key, title, rows: list.filter((r) => r.group === key) }))),
    { key: "kept-out", title: "Left out: not for court", rows: rows.filter((r) => r.not_for_court && !r.problem) },
    { key: "problem", title: "Can't go in yet", rows: rows.filter((r) => r.problem) },
  ].filter((s) => s.rows.length > 0);
}

/** `order` with one file moved a place up (-1) or down (1) among the files of its own section. */
export function moveRow(order: string[], section: BinderRow[], key: string, step: -1 | 1): string[] {
  const other = section[section.findIndex((r) => r.key === key) + step]?.key;
  if (!other) return order;
  return order.map((k) => (k === key ? other : k === other ? key : k));
}

/** The ticked files as they will stand in the binder. */
export function chosenRows(shown: Section[], ticked: (r: BinderRow) => boolean): BinderRow[] {
  return shown.flatMap((s) => s.rows).filter((r) => !r.problem && ticked(r));
}

export const pageTotal = (rows: BinderRow[]) => rows.reduce((n, r) => n + (r.pages ?? 0), 0);
