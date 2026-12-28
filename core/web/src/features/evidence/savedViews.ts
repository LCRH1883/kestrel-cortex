import type { Side } from "./evidenceList";
import type { FileView } from "./fileViews";

/** What a saved view keeps: list filters only. An open document, page, tab and checked rows are transient. */
export type ViewDefinition = FileView & {
  side: Side; q?: string; kind?: string; flag?: string; processing?: string; linked?: boolean; related?: string;
  tag?: string; relevance?: string;
  /** List order; the default (by label) is never stored. */
  sort?: string;
  /** Labels, first to last, when the sort is "custom" (the person's own order). */
  order?: string[];
};
export type SavedView = {
  id: number; name: string; definition: ViewDefinition; revision: number; updated_at: string;
  /** Filters the server left out because the case can no longer see them (e.g. "related"). */
  unavailable: string[];
};

const TEXT_FIELDS = ["q", "kind", "flag", "processing", "related", "tag", "relevance", "sort"] as const;
/** The URL parameter naming the view the list was opened from (removed when it no longer applies). */
export const SAVED_PARAM = "saved";

export function viewDefinition(side: Side, params: URLSearchParams, order: string[] = []): ViewDefinition {
  const definition: ViewDefinition = { side };
  for (const field of TEXT_FIELDS) {
    const value = params.get(field)?.trim();
    if (value && !(field === "sort" && value === "label")) definition[field] = value;
  }
  if (definition.sort === "custom") {
    if (order.length) definition.order = order;
    else delete definition.sort; // nothing is placed yet, so this is still the ordinary order
  }
  if (params.get("linked") === "1") definition.linked = true;
  const reading = params.get("reading");
  if (reading === "unreviewed" || reading === "part_read") definition.reading = reading;
  if (params.get("undated") === "1") definition.undated = true;
  const upload = params.get("upload");
  if (upload && /^\d+$/.test(upload)) definition.upload = Number(upload);
  return definition;
}

/** The evidence list's URL parameters for a view (always starting from a clean list). */
export function viewParams(view: SavedView): URLSearchParams {
  // An own order is read from the view itself (its id is in the URL).
  const { side, linked, reading, undated, upload, order: _order, ...text } = view.definition;
  const params = new URLSearchParams({ view: side });
  for (const field of TEXT_FIELDS) {
    const value = text[field as keyof typeof text];
    if (value) params.set(field, value);
  }
  if (linked) params.set("linked", "1");
  if (reading) params.set("reading", reading);
  if (undated) params.set("undated", "1");
  if (upload !== undefined) params.set("upload", String(upload));
  params.set(SAVED_PARAM, String(view.id));
  return params;
}

export function sameDefinition(a: ViewDefinition, b: ViewDefinition) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]) as Set<keyof ViewDefinition>;
  return [...keys].every((k) => String(a[k] ?? "") === String(b[k] ?? ""));
}

/** The view showing now: the one with these exact filters, or the one they were changed from. */
export function activeView(views: SavedView[], definition: ViewDefinition, savedParam: string | null) {
  const current = views.find((v) => sameDefinition(v.definition, definition));
  const changedFrom = current ? undefined : views.find((v) => String(v.id) === savedParam);
  return { current, changedFrom };
}

export function nameTaken(views: SavedView[], name: string, except?: number) {
  const wanted = name.trim().toLowerCase();
  return views.some((v) => v.id !== except && v.name.toLowerCase() === wanted);
}

// ---- Views a browser kept before they moved into the database (imported once, then removed here).

export type LegacyView = { name: string; filters: string };
const LEGACY_PREFIX = "caseorg:evidence:views:";
export const legacyKey = (username: string, code: string) => LEGACY_PREFIX + JSON.stringify([username, code]);

/** {case code: storage key} for every case this browser kept views for, for this person. */
export function legacyKeys(keys: string[], username: string): Map<string, string> {
  const found = new Map<string, string>();
  for (const key of keys) {
    if (!key.startsWith(LEGACY_PREFIX)) continue;
    try {
      const [who, code] = JSON.parse(key.slice(LEGACY_PREFIX.length));
      if (who === username && typeof code === "string" && code) found.set(code, key);
    } catch { /* not ours */ }
  }
  return found;
}

export function readLegacyViews(raw: string | null): LegacyView[] {
  if (!raw) return [];
  let parsed: unknown;
  try { parsed = JSON.parse(raw); } catch { return []; }
  if (!Array.isArray(parsed)) return [];
  return parsed.flatMap((entry) =>
    typeof entry?.name === "string" && typeof entry.filters === "string" && entry.name.trim()
      ? [{ name: entry.name.trim().slice(0, 80), filters: entry.filters.slice(0, 1000) }] : []).slice(0, 100);
}
