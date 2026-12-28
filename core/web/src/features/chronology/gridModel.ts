/** The chronology grid's model: columns, filter fields, sort and saved-view state. Pure, so it is unit tested.
 * Filter fields and sorts mirror core/caseorg_core/chronology/grid.py. */

import { cleanRows, passes, type FilterField, type FilterRow } from "@caseorg/ui/lists/filterRows.ts";
import { inOwnOrder } from "@caseorg/ui/lists/ownOrder.ts";
import { defaultLayout, normalizeLayout, widthOf, type GridColumnDef, type GridLayout } from "@caseorg/ui/lists/gridColumns.ts";

export type GridSort = "date" | "-date" | "added" | "-added" | "event" | "custom";

/** What the grid needs of an event (a subset of ChronEvent, so tests need no full records). */
export interface GridEvent {
  id: number;
  description: string;
  kind: string;
  dated: boolean;
  disputed: boolean;
  notes?: string;
  tags?: string[];
  created_at?: string;
  claims: { case: string; claim: string }[];
  roles: { party: { id: number } }[];
  accounts: { party: { id: number } | null; source: { label: string } | null }[];
}

export const COLUMNS: GridColumnDef[] = [
  { key: "date", title: "Date", defaultWidth: 150, minWidth: 110, maxWidth: 360 },
  { key: "event", title: "Event", defaultWidth: 380, minWidth: 200, required: true },
  { key: "people", title: "People", defaultWidth: 130, minWidth: 100 },
  { key: "issues", title: "Issues", defaultWidth: 110, minWidth: 80 },
  { key: "sources", title: "Sources", defaultWidth: 130, minWidth: 90 },
  { key: "status", title: "Status", defaultWidth: 160, minWidth: 100 },
  { key: "tags", title: "Tags", defaultWidth: 120, minWidth: 80 },
  { key: "kind", title: "Kind", defaultWidth: 100, minWidth: 80, defaultVisible: false },
  { key: "notes", title: "Notes", defaultWidth: 220, minWidth: 100, defaultVisible: false },
  { key: "added", title: "Added", defaultWidth: 120, minWidth: 90, defaultVisible: false },
];

export const DEFAULT_LAYOUT: GridLayout = defaultLayout(COLUMNS, ["date"]);

const STEP_ASIDE = ["added", "notes", "kind", "tags", "issues", "people", "sources"];
const EVENT_ROOM = 240;
const EVENT_LEAST = 160;

/** The layout as it is drawn in `room` pixels: less-used columns step aside until the rest fits, and the event text
 * takes the space that is left. The chosen layout itself never changes. */
export function fitLayout(layout: GridLayout, room: number): { layout: GridLayout; aside: string[] } {
  if (!room) return { layout, aside: [] };
  const wide = (key: string) => widthOf(COLUMNS.find((c) => c.key === key)!, layout);
  let columns = layout.columns;
  const others = () => columns.reduce((sum, key) => sum + (key === "event" ? 0 : wide(key)), 0);
  const aside: string[] = [];
  for (const key of STEP_ASIDE) {
    if (others() + EVENT_ROOM <= room) break;
    if (!columns.includes(key)) continue;
    columns = columns.filter((k) => k !== key);
    aside.push(key);
  }
  const event = Math.max(EVENT_LEAST, room - others());
  return { layout: { ...layout, columns, widths: { ...layout.widths, event } }, aside };
}

/** Ready-made views beside the saved ones: each is a filter anyone could set by hand. */
export const BUILT_IN: { key: string; label: string; filters: FilterRow[] }[] = [
  { key: "disputed", label: "Disputed", filters: [{ field: "status", op: "any", values: ["disputed"] }] },
  { key: "no-source", label: "No source yet", filters: [{ field: "source", op: "empty" }] },
];

/** The ready-made view the grid shows exactly, when no saved view is open. */
export function builtInOf(state: GridState): string | undefined {
  if (state.q.trim()) return undefined;
  const now = JSON.stringify(cleanRows(state.filters));
  return BUILT_IN.find((b) => JSON.stringify(cleanRows(b.filters)) === now)?.key;
}

export const SORTS: { value: GridSort; label: string }[] = [
  { value: "date", label: "Oldest first" },
  { value: "-date", label: "Newest first" },
  { value: "added", label: "Added, oldest first" },
  { value: "-added", label: "Added, newest first" },
  { value: "event", label: "Event, A to Z" },
  { value: "custom", label: "My own order" },
];

/** Filter fields with the values this case offers (issues, people and tags come from the loaded rows). */
export function filterFields(opts: {
  issues: { value: string; label: string }[];
  people: { value: string; label: string }[];
  tags: string[];
  sources: string[];
}): FilterField[] {
  return [
    { key: "issue", label: "Issue", options: opts.issues },
    { key: "person", label: "Person", options: opts.people },
    { key: "tag", label: "Tag", options: opts.tags.map((t) => ({ value: t, label: t })) },
    { key: "source", label: "Source", options: opts.sources.map((s) => ({ value: s, label: s })) },
    { key: "status", label: "Status", ops: ["any", "none"],
      options: [{ value: "disputed", label: "Disputed" }, { value: "not_disputed", label: "Not disputed" }] },
    { key: "kind", label: "Kind", ops: ["any", "none"],
      options: [{ value: "core", label: "Core event" }, { value: "context", label: "Context" }] },
    { key: "notes", label: "Notes", ops: ["empty", "not_empty"] },
    { key: "date", label: "Date", ops: ["empty", "not_empty"] },
  ];
}

export function valuesOf(e: GridEvent, field: string, code: string): string[] {
  switch (field) {
    case "issue": return e.claims.filter((c) => c.case === code).map((c) => c.claim);
    case "person": return [...new Set([
      ...e.roles.map((r) => r.party.id),
      ...e.accounts.flatMap((a) => (a.party ? [a.party.id] : [])),
    ])].map(String);
    case "tag": return e.tags ?? [];
    case "kind": return [e.kind];
    case "status": return [e.disputed ? "disputed" : "not_disputed"];
    case "source": return [...new Set(e.accounts.flatMap((a) => (a.source ? [a.source.label] : [])))];
    case "notes": return e.notes ? [e.notes] : [];
    case "date": return e.dated ? ["dated"] : [];
    default: return [];
  }
}

/** Rows the view shows: filter rows, then the search box (event text and notes). Keeps the given order. */
export function visibleRows<T extends GridEvent>(rows: T[], code: string, filters: FilterRow[], query = ""): T[] {
  const q = query.trim().toLocaleLowerCase();
  return rows.filter((e) => passes((f) => valuesOf(e, f, code), filters)
    && (!q || `${e.description} ${e.notes ?? ""}`.toLocaleLowerCase().includes(q)));
}

/** Old links used ?order=desc (newest first) or ?order=asc; they map to the grid's sorts. */
export function legacySort(order: string | null): GridSort | null {
  if (order === "desc") return "-date";
  if (order === "asc") return "date";
  return null;
}

/** The server sends rows in date order (qualifiers and manual order applied); other sorts start from that. */
export function sortRows<T extends GridEvent>(rows: T[], sort: GridSort, order: number[] = []): T[] {
  if (sort === "date") return rows;
  if (sort === "custom") return inOwnOrder(rows, order, (e) => e.id);
  if (sort === "-date") return [...rows.filter((e) => e.dated).reverse(), ...rows.filter((e) => !e.dated)];
  const out = [...rows];
  if (sort === "event") out.sort((a, b) => a.description.localeCompare(b.description, undefined, { sensitivity: "base" }) || a.id - b.id);
  else out.sort((a, b) => (a.created_at ?? "").localeCompare(b.created_at ?? "") || a.id - b.id);
  if (sort === "-added") out.reverse();
  return out;
}

// ------------------------------------------------------------------ saved views

/** A saved view's settings, as the server stores them (platform/saved_views.py). */
export interface ViewDefinition {
  surface?: string;
  filters?: FilterRow[];
  columns?: string[];
  widths?: Record<string, number>;
  pinned?: string[];
  sort?: GridSort;
  /** Event ids, first to last, when the sort is "custom". */
  order?: number[];
  density?: "comfortable" | "compact";
  starred?: boolean;
  q?: string;
}

export interface SavedView {
  id: number;
  name: string;
  definition: ViewDefinition;
  revision: number;
  starred: boolean;
}

/** What the grid is showing now. */
export interface GridState {
  filters: FilterRow[];
  layout: GridLayout;
  sort: GridSort;
  /** The person's own order (sort "custom"); events it leaves out follow by date. */
  order?: number[];
  q: string;
}

export const EMPTY_STATE: GridState = { filters: [], layout: DEFAULT_LAYOUT, sort: "date", q: "" };

/** The definition for the current state, defaults left out (as the server stores it). */
export function definitionOf(state: GridState, starred = false): ViewDefinition {
  const out: ViewDefinition = {};
  const filters = cleanRows(state.filters);
  if (filters.length) out.filters = filters;
  out.columns = state.layout.columns;
  if (Object.keys(state.layout.widths).length) out.widths = state.layout.widths;
  if (state.layout.pinned.length) out.pinned = state.layout.pinned;
  if (state.sort === "custom") {
    if (state.order?.length) Object.assign(out, { sort: "custom", order: state.order });
  } else if (state.sort !== "date") out.sort = state.sort;
  if (state.layout.density === "compact") out.density = "compact";
  if (state.q.trim()) out.q = state.q.trim();
  if (starred) out.starred = true;
  return out;
}

export function stateOf(definition: ViewDefinition): GridState {
  return {
    filters: definition.filters ?? [],
    layout: normalizeLayout(COLUMNS, {
      columns: definition.columns ?? DEFAULT_LAYOUT.columns,
      widths: definition.widths ?? {},
      pinned: definition.pinned ?? [],
      density: definition.density ?? "comfortable",
    }),
    sort: definition.sort ?? "date",
    ...(definition.order ? { order: definition.order } : {}),
    q: definition.q ?? "",
  };
}

function canonical(d: ViewDefinition): string {
  const { surface: _s, starred: _st, ...rest } = d;
  const keys = Object.keys(rest).sort() as (keyof typeof rest)[];
  return JSON.stringify(keys.map((k) => [k, rest[k]]));
}

/** Whether the grid differs from the view it was opened from (starring is not a change of the view). */
export function isChanged(view: SavedView | undefined, state: GridState): boolean {
  const base = view ? stateOf(view.definition) : EMPTY_STATE;
  return canonical(definitionOf(base)) !== canonical(definitionOf(state));
}

/** Which of "Save view changes / Save as new / Discard" to offer. */
export function viewActions(view: SavedView | undefined, state: GridState) {
  const changed = isChanged(view, state);
  return { saveChanges: changed && !!view, saveAsNew: changed || !view, discard: changed };
}

/** The view the list opens on: the starred one, else none (all events). */
export function openingView(views: SavedView[]): SavedView | undefined {
  return views.find((v) => v.starred);
}

/** How many loaded rows each view would show, for the left panel. */
export function viewCounts<T extends GridEvent>(views: SavedView[], rows: T[], code: string): Record<number, number> {
  return Object.fromEntries(views.map((v) => [v.id, visibleRows(rows, code, v.definition.filters ?? [], v.definition.q).length]));
}
