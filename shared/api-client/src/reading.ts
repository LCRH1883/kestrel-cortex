import { api } from "./api";

/** One person's progress through the current version of an item (server: review/reading.py). */
export interface ReadingProgress {
  label: string;
  title: string;
  version: number;
  page_count: number | null;
  pages_seen: number;
  /** Whole percent; 100 only when every page was seen; null when the page count is unknown. */
  percent: number | null;
  complete: boolean;
  last_page: number | null;
  updated_at: string | null;
  /** Only for a single version. */
  seen?: number[];
}

export interface ReaderBookmark {
  id: number;
  parent: number | null;
  title: string;
  page: number;
  position: number;
}

const enc = encodeURIComponent;
const versionPath = (code: string, label: string, version: number) =>
  `/api/proceedings/${enc(code)}/evidence/${enc(label)}/versions/${version}`;

export const readingKeys = {
  case: (code: string) => ["reading-progress", code] as const,
  resume: (code: string) => ["reading-progress", code, "resume"] as const,
  version: (code: string, label: string, version: number) => ["reading-progress-version", code, label, version] as const,
  bookmarks: (code: string, label: string, version: number) => ["reader-bookmarks", code, label, version] as const,
};

/** Progress on every item this person has started in the case. */
export function caseReading(code: string): Promise<{ items: ReadingProgress[] }> {
  return api(`/api/proceedings/${enc(code)}/reading-progress`);
}

/** Started but not finished, most recent first. */
export function resumeReading(code: string, limit = 6): Promise<{ items: ReadingProgress[] }> {
  return api(`/api/proceedings/${enc(code)}/reading-progress?part_read=1&limit=${limit}`);
}

export function versionReading(code: string, label: string, version: number): Promise<ReadingProgress> {
  return api(`${versionPath(code, label, version)}/reading-progress`);
}

export function recordPagesSeen(
  code: string, label: string, version: number, pages: number[], lastPage?: number,
): Promise<ReadingProgress> {
  return api(`${versionPath(code, label, version)}/reading-progress`, {
    method: "POST",
    body: JSON.stringify({ pages, ...(lastPage ? { last_page: lastPage } : {}) }),
  });
}

export function listBookmarks(code: string, label: string, version: number): Promise<{ bookmarks: ReaderBookmark[] }> {
  return api(`${versionPath(code, label, version)}/bookmarks`);
}

export function addBookmark(
  code: string, label: string, version: number, body: { title: string; page: number; parent?: number | null },
): Promise<ReaderBookmark> {
  return api(`${versionPath(code, label, version)}/bookmarks`, { method: "POST", body: JSON.stringify(body) });
}

export function changeBookmark(
  code: string, label: string, version: number, id: number,
  body: Partial<Pick<ReaderBookmark, "title" | "page" | "parent" | "position">>,
): Promise<ReaderBookmark> {
  return api(`${versionPath(code, label, version)}/bookmarks/${id}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function deleteBookmark(code: string, label: string, version: number, id: number): Promise<{ deleted: number }> {
  return api(`${versionPath(code, label, version)}/bookmarks/${id}`, { method: "DELETE" });
}
