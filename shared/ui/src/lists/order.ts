export type Fields<T> = Record<string, (row: T) => string | number | null | undefined>;
export type View = { query: string; sort: string; descending: boolean; filters: Record<string, string> };
export const defaultView: View = { query: "", sort: "", descending: false, filters: {} };
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

export function listRows<T>(rows: T[], fields: Fields<T>, view: View) {
  const terms = view.query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  const tests = Object.entries(view.filters)
    .filter(([key, value]) => Object.hasOwn(fields, key) && value.trim())
    .map(([key, value]) => ({ read: fields[key], value: value.trim().toLocaleLowerCase() }));
  const result = tests.length || terms.length ? rows.filter(row => {
    if (!tests.every(({ read, value }) => String(read(row) ?? "").toLocaleLowerCase().includes(value))) return false;
    if (!terms.length) return true;
    const text = Object.values(fields).map(field => field(row)).join(" ").toLocaleLowerCase();
    return terms.every(term => text.includes(term));
  }) : rows;
  const read = fields[view.sort];
  if (!read) return result;
  return [...result].sort((a, b) => {
    const left = read(a), right = read(b);
    if (typeof left === "number" && typeof right === "number") return view.descending ? right - left : left - right;
    const x = String(left ?? "").trim(), y = String(right ?? "").trim();
    if (!x || !y) return Number(!x) - Number(!y);
    return collator.compare(x, y) * (view.descending ? -1 : 1);
  });
}

/** Sort siblings independently and keep the path to each matching record. */
export function treeRows<T extends { children?: T[] }>(rows: T[], fields: Fields<T>, view: View): T[] {
  const matches = new Set(listRows(rows, fields, { ...view, sort: "" }));
  const kept: T[] = [];
  for (const row of rows) {
    const children = row.children && treeRows(row.children, fields, view);
    if (children?.length || matches.has(row)) kept.push(children ? { ...row, children } : row);
  }
  return listRows(kept, fields, { ...defaultView, sort: view.sort, descending: view.descending });
}
