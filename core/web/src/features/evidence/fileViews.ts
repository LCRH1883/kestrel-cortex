import type { EvidenceRow, EvidenceUpload } from "@caseorg/api-client/api";
import type { Side } from "./evidenceList";

/** Evidence › Files view tabs: All files, Not read, Part-read, No date yet, then one per upload (newest first).
 * The same rules as the server's review/list_views.py, applied to the scoped list already loaded. */

export type Reading = "unreviewed" | "part_read";
export interface FileView {
  reading?: Reading;
  undated?: boolean;
  upload?: number;
}
/** This person's progress per label (only items they have started). */
export type ProgressByLabel = Map<string, { pages_seen: number; complete: boolean }>;

export const READING_TABS: { key: Reading | "undated"; label: string }[] = [
  { key: "unreviewed", label: "Not read" },
  { key: "part_read", label: "Part-read" },
  { key: "undated", label: "No date yet" },
];
/** Uploads shown as tabs; older ones move to the "Uploads" filter. */
export const UPLOAD_TABS = 3;
export const ALL_FILES = "files";

export const PRIVILEGE: { value: Side; label: string }[] = [
  { value: "court", label: "Not marked privileged" },
  { value: "privileged", label: "Privileged — not for court" },
  { value: "all", label: "All evidence" },
];

export function readingState(progress: ProgressByLabel | undefined, label: string): Reading | "complete" {
  const p = progress?.get(label);
  if (!p || !p.pages_seen) return "unreviewed";
  return p.complete ? "complete" : "part_read";
}

/** The date the Document date column shows: the user's, or an email's or chat's own. */
export function isDated(row: EvidenceRow) {
  return !!(row.details?.document_date || row.document_date);
}

export function fileView(params: URLSearchParams): FileView {
  const view: FileView = {};
  const reading = params.get("reading");
  if (reading === "unreviewed" || reading === "part_read") view.reading = reading;
  if (params.get("undated") === "1") view.undated = true;
  const upload = params.get("upload");
  if (upload && /^\d+$/.test(upload)) view.upload = Number(upload);
  return view;
}

export function matchesFileView(row: EvidenceRow, view: FileView, progress: ProgressByLabel | undefined) {
  if (view.reading && readingState(progress, row.label) !== view.reading) return false;
  if (view.undated && isDated(row)) return false;
  if (view.upload !== undefined && row.upload?.id !== view.upload) return false;
  return true;
}

/** The tab a file view is: exactly one of these filters (or none: All files). Null when none applies. */
export function fileTabKey(view: FileView, tabUploads: number[]): string | null {
  const set = [view.reading, view.undated, view.upload].filter((v) => v !== undefined);
  if (!set.length) return ALL_FILES;
  if (set.length > 1) return null;
  if (view.reading) return view.reading;
  if (view.undated) return "undated";
  return tabUploads.includes(view.upload!) ? `upload:${view.upload}` : null;
}

/** URL changes that open a built-in tab, clearing the other tab filters. */
export function fileTabPatch(key: string): Record<string, string> {
  const patch = { reading: "", undated: "", upload: "" };
  if (key === "unreviewed" || key === "part_read") patch.reading = key;
  else if (key === "undated") patch.undated = "1";
  else if (key.startsWith("upload:")) patch.upload = key.slice(7);
  return patch;
}

/** Uploads worth a tab or a filter option: only those with files on this side (an empty one is never shown). */
export function shownUploads<T extends EvidenceUpload & { count: number }>(uploads: T[]) {
  return uploads.filter((u) => u.count > 0);
}

const KINDS: Record<string, string> = { email: "Email import", chat: "Chat import", seed: "Demo files", scan: "Scan" };
const day = (d: Date) => `${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })}`;

/** "Upload 1 Dec"; the time is added when two uploads share a day, the year when it is not this year. */
export function uploadName(upload: EvidenceUpload, all: EvidenceUpload[], now = new Date()) {
  const when = new Date(upload.created_at);
  const sameDay = all.some((u) => u.id !== upload.id && new Date(u.created_at).toDateString() === when.toDateString());
  const time = sameDay ? `, ${String(when.getHours()).padStart(2, "0")}:${String(when.getMinutes()).padStart(2, "0")}` : "";
  const year = when.getFullYear() !== now.getFullYear() ? ` ${when.getFullYear()}` : "";
  return `${KINDS[upload.source_type] ?? "Upload"} ${day(when)}${year}${time}`;
}

/** After a "Privilege" choice: the chosen side, or on removing it, all evidence (from the default) or the default. */
export function privilegeAfter(current: Side, chosen: string[]): Side {
  const next = PRIVILEGE.find((p) => p.value === chosen[0]);
  if (next) return next.value;
  return current === "court" ? "all" : "court";
}
