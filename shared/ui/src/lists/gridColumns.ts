/** Grid layout for RecordTable: which columns show, in what order, how wide, which stay pinned, and row height.
 * Pure functions: the chooser, the headers and saved views all go through these. */

export type Density = "comfortable" | "compact";

export interface GridColumnDef {
  key: string;
  title: string;
  defaultWidth: number;
  minWidth?: number;
  maxWidth?: number;
  /** Shown when nothing was chosen yet. */
  defaultVisible?: boolean;
  /** Always shown (e.g. the event text); the chooser lists it without a checkbox. */
  required?: boolean;
}

export interface GridLayout {
  /** Shown columns, in order. */
  columns: string[];
  widths: Record<string, number>;
  /** Pinned columns stay in view at the left when the grid scrolls sideways. */
  pinned: string[];
  density: Density;
}

export const WIDTH_MIN = 40;
export const WIDTH_MAX = 1200;

export function defaultLayout(defs: GridColumnDef[], pinned: string[] = []): GridLayout {
  return {
    columns: defs.filter((d) => d.required || d.defaultVisible !== false).map((d) => d.key),
    widths: {},
    pinned: pinned.filter((k) => defs.some((d) => d.key === k)),
    density: "comfortable",
  };
}

/** A stored or saved layout made safe: unknown keys dropped, required columns put back, widths clamped. */
export function normalizeLayout(defs: GridColumnDef[], raw: Partial<GridLayout> | null | undefined): GridLayout {
  const base = defaultLayout(defs);
  if (!raw) return base;
  const known = new Map(defs.map((d) => [d.key, d]));
  const columns = Array.isArray(raw.columns) ? [...new Set(raw.columns.filter((k) => known.has(k)))] : base.columns;
  for (const d of defs) if (d.required && !columns.includes(d.key)) columns.splice(Math.min(1, columns.length), 0, d.key);
  const widths: Record<string, number> = {};
  for (const [k, v] of Object.entries(raw.widths ?? {})) {
    const def = known.get(k);
    if (def && typeof v === "number" && Number.isFinite(v)) widths[k] = clampWidth(def, v);
  }
  const pinned = Array.isArray(raw.pinned) ? raw.pinned.filter((k) => columns.includes(k)) : base.pinned;
  return { columns, widths, pinned, density: raw.density === "compact" ? "compact" : "comfortable" };
}

export function clampWidth(def: GridColumnDef, width: number): number {
  const min = Math.max(WIDTH_MIN, def.minWidth ?? WIDTH_MIN);
  const max = Math.min(WIDTH_MAX, def.maxWidth ?? WIDTH_MAX);
  return Math.round(Math.max(min, Math.min(max, width)));
}

export function widthOf(def: GridColumnDef, layout: GridLayout): number {
  return layout.widths[def.key] ?? def.defaultWidth;
}

/** The shown columns in display order: pinned first (in their own order), then the rest. */
export function arrange(defs: GridColumnDef[], layout: GridLayout): (GridColumnDef & { width: number; pinned: boolean })[] {
  const byKey = new Map(defs.map((d) => [d.key, d]));
  const shown = layout.columns.map((k) => byKey.get(k)).filter((d): d is GridColumnDef => !!d);
  const pinned = shown.filter((d) => layout.pinned.includes(d.key));
  const rest = shown.filter((d) => !layout.pinned.includes(d.key));
  return [...pinned, ...rest].map((d) => ({ ...d, width: widthOf(d, layout), pinned: layout.pinned.includes(d.key) }));
}

export function toggleColumn(defs: GridColumnDef[], layout: GridLayout, key: string): GridLayout {
  const def = defs.find((d) => d.key === key);
  if (!def || def.required) return layout;
  if (layout.columns.includes(key)) {
    return { ...layout, columns: layout.columns.filter((k) => k !== key), pinned: layout.pinned.filter((k) => k !== key) };
  }
  // Put it back where it sits in the full list, after the nearest shown column before it.
  const order = defs.map((d) => d.key);
  const at = order.indexOf(key);
  const before = order.slice(0, at).reverse().find((k) => layout.columns.includes(k));
  const columns = [...layout.columns];
  columns.splice(before ? columns.indexOf(before) + 1 : 0, 0, key);
  return { ...layout, columns };
}

/** Move a shown column one place (delta -1 or 1) or to a position; out-of-range moves change nothing. */
export function moveColumn(layout: GridLayout, key: string, delta: number): GridLayout {
  const from = layout.columns.indexOf(key);
  const to = from + delta;
  if (from < 0 || to < 0 || to >= layout.columns.length || delta === 0) return layout;
  const columns = [...layout.columns];
  columns.splice(from, 1);
  columns.splice(to, 0, key);
  return { ...layout, columns };
}

/** Drop ``key`` where ``target`` is (drag and drop in the chooser). */
export function placeColumn(layout: GridLayout, key: string, target: string): GridLayout {
  const from = layout.columns.indexOf(key);
  const to = layout.columns.indexOf(target);
  if (from < 0 || to < 0 || from === to) return layout;
  return moveColumn(layout, key, to - from);
}

export function togglePin(layout: GridLayout, key: string): GridLayout {
  if (!layout.columns.includes(key)) return layout;
  const pinned = layout.pinned.includes(key) ? layout.pinned.filter((k) => k !== key) : [...layout.pinned, key];
  return { ...layout, pinned };
}

export function setWidth(defs: GridColumnDef[], layout: GridLayout, key: string, width: number): GridLayout {
  const def = defs.find((d) => d.key === key);
  if (!def) return layout;
  const widths = { ...layout.widths };
  const next = clampWidth(def, width);
  if (next === def.defaultWidth) delete widths[key];
  else widths[key] = next;
  return { ...layout, widths };
}

/** Columns whose title matches the chooser's search box (case and accents ignored). */
export function chooserMatches(defs: GridColumnDef[], query: string): GridColumnDef[] {
  const fold = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase();
  const q = fold(query.trim());
  return q ? defs.filter((d) => fold(d.title).includes(q)) : defs;
}

/** The header checkbox's state: none, some or all of the shown rows ticked. */
export function checkState(ticked: number, shown: number): "none" | "some" | "all" {
  if (!ticked || !shown) return "none";
  return ticked >= shown ? "all" : "some";
}

/** "18 of 212 events"; "212 events" when nothing is filtered out. */
export function countLine(shown: number, total: number, noun: [string, string]): string {
  const word = total === 1 ? noun[0] : noun[1];
  return shown === total ? `${total} ${word}` : `${shown} of ${total} ${word}`;
}
