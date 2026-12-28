/** Pure helpers for ViewTabs and FilterBar (tab order, keyboard moves, facet pills). No React here, so they test
 * with node --test. */

/** Starred tabs first; otherwise the screen's own order is kept. */
export function orderTabs<T extends { starred?: boolean }>(tabs: readonly T[]): T[] {
  return [...tabs.filter((t) => t.starred), ...tabs.filter((t) => !t.starred)];
}

/** Keep the active tab visible. Reserve a place for More when the row cannot show every view. */
export function splitTabs<T extends { key: string }>(
  tabs: readonly T[], active: string | null, compact = false,
): { shown: T[]; more: T[] } {
  const limit = compact ? 3 : 6;
  if (tabs.length <= limit) return { shown: [...tabs], more: [] };
  const at = tabs.findIndex((t) => t.key === active);
  const last = limit - 2;
  const shown = tabs.filter((_, i) => i < last || i === Math.max(last, at));
  return { shown, more: tabs.filter((t) => !shown.includes(t)) };
}

/** The tab an arrow, Home or End key moves to (wrapping), or null for any other key. */
export function nextTabIndex(index: number, key: string, count: number): number | null {
  if (count <= 0) return null;
  if (key === "ArrowRight") return (index + 1) % count;
  if (key === "ArrowLeft") return (index - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

export interface FacetOption {
  value: string;
  label: string;
  /** How many rows this option would show; left out when the screen cannot tell. */
  count?: number;
}

/** One "+ Filter" field: a list of options. Multi-select unless `multiple: false`. */
export interface FacetField {
  key: string;
  label: string;
  /** Heading the field sits under in the "+ Filter" menu, e.g. "Review". */
  section?: string;
  options: FacetOption[];
  multiple?: boolean;
}

/** The chosen values per field key. A field with no values is not filtering. */
export type FacetValue = Record<string, string[]>;

/** One pill per field with values: "Kind: Email, PDF". Values no longer offered still show by their raw value. */
export function facetPills(fields: readonly FacetField[], value: FacetValue): { key: string; text: string }[] {
  return fields.flatMap((field) => {
    const chosen = value[field.key] ?? [];
    if (!chosen.length) return [];
    const names = chosen.map((v) => field.options.find((o) => o.value === v)?.label ?? v);
    return [{ key: field.key, text: `${field.label}: ${names.join(", ")}` }];
  });
}

/** Choose or unchoose an option. A single-select field swaps to the new option, or clears when it was already on. */
export function toggleFacet(value: FacetValue, field: FacetField, option: string): FacetValue {
  const chosen = value[field.key] ?? [];
  const on = chosen.includes(option);
  const next = field.multiple === false
    ? (on ? [] : [option])
    : (on ? chosen.filter((v) => v !== option) : [...chosen, option]);
  return { ...value, [field.key]: next };
}

export function removeFacet(value: FacetValue, key: string): FacetValue {
  return { ...value, [key]: [] };
}

/** How many fields are filtering. */
export function activeFacets(value: FacetValue): number {
  return Object.values(value).filter((v) => v.length > 0).length;
}

/** Fields grouped under their section headings, sections in first-seen order. */
export function facetSections(fields: readonly FacetField[]): { section: string; fields: FacetField[] }[] {
  const groups = new Map<string, FacetField[]>();
  for (const field of fields) {
    const section = field.section ?? "";
    groups.set(section, [...(groups.get(section) ?? []), field]);
  }
  return [...groups].map(([section, list]) => ({ section, fields: list }));
}
