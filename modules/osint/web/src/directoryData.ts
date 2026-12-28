import { investigationUrl } from "./data";
import type { Original } from "./evidenceData";
import type { Reliability, SourceAssessment } from "./sourceReviewData";

interface Entry {
  id: number;
  title: string;
  url: string;
  at: string;
}

export interface DirectoryCapture extends Entry {
  type: "capture";
  kind: Original["kind"];
  filename: string;
  publisher: string;
  series: string;
  version: number;
  version_count: number;
  bookmark_id: number | null;
  bookmark_title?: string;
  rating: Reliability;
  assessment: SourceAssessment;
  receipt: Pick<Original, "size" | "sha256" | "published_at" | "observed_at" | "limitations" | "report_allowed">;
}

export interface DirectoryBookmark extends Entry {
  type: "bookmark";
  capture_count: number;
}

export const directoryCounts = {
  captures: "Captures", bookmarks: "Bookmarks", unassessed: "Unassessed captures", uncaptured: "Uncaptured bookmarks",
};
type Counts = Record<keyof typeof directoryCounts, number>;

export interface DirectoryGroup {
  key: string;
  basis: "website" | "publisher" | "unknown" | "series" | "bookmark";
  label: string;
  counts: Counts;
  items: (DirectoryCapture | DirectoryBookmark)[];
}

export interface DirectoryPage {
  counts: Counts;
  groups: DirectoryGroup[];
  total: number;
  page: number;
  page_size: number;
}

export function directoryUrl(id: number, params?: URLSearchParams) {
  return investigationUrl(id, "evidence") + "?view=sources" + (params?.size ? "&" + params : "");
}

export function directoryFilters(search: URLSearchParams) {
  const params = new URLSearchParams();
  for (const name of ["by", "q", "filter", "group", "bookmark", "series", "page"]) {
    const value = search.get(name);
    if (value) params.set(name, value);
  }
  return params;
}

export function directoryDetail(id: number, params: URLSearchParams, selected?: Record<string, string>) {
  const next = new URLSearchParams(selected);
  if (params.get("by") === "website") next.set("by", "website");
  return directoryUrl(id, next);
}

export const bookmarkUrl = (id: number, bookmark: number) =>
  investigationUrl(id, "evidence") + "?view=references&item=" + bookmark;
