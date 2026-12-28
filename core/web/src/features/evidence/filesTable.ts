/** Files table (CF3): columns, document dates, folders and bulk-details Undo. Pure; tested without a browser. */

export type DatePrecision = "day" | "month" | "year";

export interface DetailValues {
  document_date: string | null;
  date_precision: DatePrecision;
  document_type: string;
  author: string;
  recipients: string[];
  custodian: string;
  document_number: string;
  source_folder: string;
  memo: string;
}

/** The columns a person can show or hide. Label and Title always show. */
export const FILE_COLUMNS = [
  { key: "date", title: "Document date" },
  { key: "type", title: "Type" },
  { key: "author", title: "Author" },
  { key: "pages", title: "Pages" },
  { key: "events", title: "Events" },
  { key: "status", title: "Status" },
  { key: "exhibit", title: "Exhibit" },
  { key: "processing", title: "Processing" },
  { key: "folder", title: "Folder" },
] as const;
export type FileColumn = (typeof FILE_COLUMNS)[number]["key"];
export const DEFAULT_HIDDEN: FileColumn[] = ["processing", "folder"];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "4 Mar 2025", "Mar 2025" or "2025" as the precision says; "" with no date. Never shifts by time zone. */
export function documentDate(date: string | null | undefined, precision: string = "day"): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(date ?? "");
  if (!m) return "";
  const [, y, mo, d] = m;
  if (precision === "year") return y;
  if (precision === "month") return `${MONTHS[Number(mo) - 1]} ${y}`;
  return `${Number(d)} ${MONTHS[Number(mo) - 1]} ${y}`;
}

export function eventsText(n: number | undefined): string {
  const count = n ?? 0;
  return `${count} ${count === 1 ? "event" : "events"}`;
}

/** Hidden columns, read back from storage; unknown keys are dropped and a broken value gives the default. */
export function readHidden(raw: string | null): FileColumn[] {
  if (raw === null) return [...DEFAULT_HIDDEN];
  try {
    const list = JSON.parse(raw);
    const keys = new Set<string>(FILE_COLUMNS.map((c) => c.key));
    return Array.isArray(list) ? list.filter((k): k is FileColumn => typeof k === "string" && keys.has(k)) : [...DEFAULT_HIDDEN];
  } catch {
    return [...DEFAULT_HIDDEN];
  }
}

export interface FolderNode {
  /** Full path, "" for the files with no folder. */
  path: string;
  name: string;
  depth: number;
  /** Files in this folder and every folder below it. */
  count: number;
}

/** A flat, ordered folder tree with counts, from each row's source folder. Files with no folder come last. */
export function folderTree(folders: (string | undefined | null)[]): FolderNode[] {
  const counts = new Map<string, number>();
  let loose = 0;
  for (const raw of folders) {
    const folder = (raw ?? "").replace(/\/+$/, "");
    if (!folder) {
      loose += 1;
      continue;
    }
    const parts = folder.split("/");
    for (let i = 1; i <= parts.length; i += 1) {
      const path = parts.slice(0, i).join("/");
      counts.set(path, (counts.get(path) ?? 0) + 1);
    }
  }
  const nodes = [...counts].sort(([a], [b]) => a.localeCompare(b)).map(([path, count]) => {
    const parts = path.split("/");
    return { path, name: parts[parts.length - 1], depth: parts.length - 1, count };
  });
  return loose ? [...nodes, { path: "", name: "Not in a folder", depth: 0, count: loose }] : nodes;
}

/** Does a row's folder sit in the chosen folder (or below it)? "" chooses the files with no folder. */
export function inFolder(folder: string | undefined | null, chosen: string): boolean {
  const own = folder ?? "";
  if (!chosen) return !own;
  return own === chosen || own.startsWith(`${chosen}/`);
}

export type BulkOutcome = {
  changed: string[]; unchanged: string[]; missing: string[]; locked: string[];
  before: Record<string, Partial<DetailValues>>; preview?: boolean;
};

function count(n: number) {
  return `${n} ${n === 1 ? "item" : "items"}`;
}

/** Plain words for a bulk-details answer (preview or saved). */
export function bulkText(result: BulkOutcome): string {
  const verb = result.preview ? "will change" : "changed";
  return [
    result.changed.length ? `${count(result.changed.length)} ${verb}.` : "Nothing to change.",
    result.unchanged.length ? `${count(result.unchanged.length)} already ${result.preview ? "match" : "matched"}.` : "",
    result.locked.length ? `${count(result.locked.length)} keep the date, author and people from the email or chat.` : "",
    result.missing.length ? `Unavailable in this case — ${result.missing.length <= 3 ? result.missing.join(", ") : count(result.missing.length)}.` : "",
  ].filter(Boolean).join(" ");
}

/** The request that puts back what a saved change replaced, or undefined when it changed nothing. */
export function undoRequest(result: BulkOutcome): { restore: BulkOutcome["before"] } | undefined {
  return Object.keys(result.before).length ? { restore: result.before } : undefined;
}

/** Only the fields a person filled in the bulk form; empty fields are left alone on every item. */
export function bulkChanges(form: Partial<Record<keyof DetailValues, string>>): Partial<DetailValues> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(form)) {
    const text = (value ?? "").trim();
    if (!text) continue;
    out[key] = key === "recipients" ? text.split(/[;\n]/).map((s) => s.trim()).filter(Boolean) : text;
  }
  if (out.document_date && !out.date_precision) out.date_precision = "day";
  return out as Partial<DetailValues>;
}

/** The uncustomized Title column expands with the workspace. */
export const TITLE_MIN_WIDTH = 260;
/** The room a title should have before the less-used columns get theirs. */
export const TITLE_ROOM = 400;
export const MAX_FILE_COLUMN_WIDTH = 1200;

export function fileColumnWidth(saved: unknown, fallback: number, min: number): number {
  const width = typeof saved === "number" && Number.isFinite(saved) ? saved : fallback;
  return Math.round(Math.max(min, Math.min(MAX_FILE_COLUMN_WIDTH, width)));
}

/** Columns that leave first when the table is wider than its place. Date, Status and Reviewed always stay. */
const STEP_ASIDE: FileColumn[] = ["folder", "processing", "events", "exhibit", "author", "pages", "type"];

/** The columns to leave out so the table fits `available` pixels, judged by the columns' own widths. */
export function stepAside(columns: { key?: unknown; width?: number | string }[], available: number, selection: number): FileColumn[] {
  if (!available) return [];
  let over = tableWidth(columns.map((c) => (c.key === "title" ? { width: TITLE_ROOM } : c)), selection) - available;
  const out: FileColumn[] = [];
  for (const key of STEP_ASIDE) {
    if (over <= 0) break;
    const width = columns.find((c) => c.key === key)?.width;
    if (typeof width !== "number") continue;
    out.push(key);
    over -= width;
  }
  return out;
}

/** Sum only visible, sized columns; the spacer takes any unused viewport width. */
export function tableWidth(columns: { width?: number | string }[], selection: number): number {
  return selection + columns.reduce((sum, c) => sum + (typeof c.width === "number" ? c.width : 0), 0);
}
