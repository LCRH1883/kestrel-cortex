import { api } from "@caseorg/api-client/http";
import { useQuery } from "@tanstack/react-query";
import { originalUrl, originalsKey, originalsPath } from "./evidenceData";
import type { ArchiveManifest, ArchivePage } from "./importData";

const utcTime = new Intl.DateTimeFormat(undefined, { timeZone: "UTC", dateStyle: "medium", timeStyle: "long" });
export const archiveTime = (value: string) => utcTime.format(new Date(value));
export const captureLabel = (page: ArchivePage) => `${page.number}. ${page.title || page.url} · ${archiveTime(page.captured_at)}`;
export const replayUrl = (id: number, original: number, page: number) => originalUrl(id, original) + "&page=" + page;

export function compareUrl(id: number, original: number, page?: number, other?: number, otherPage?: number) {
  const params = new URLSearchParams({ compare: "1" });
  if (page) params.set("page", String(page));
  if (other) params.set("other_original", String(other));
  if (otherPage) params.set("other_page", String(otherPage));
  return originalUrl(id, original) + "&" + params;
}

export function useArchiveManifest(id: number, original?: number) {
  return useQuery({
    queryKey: [...originalsKey(id), original, "wacz", "manifest"],
    queryFn: ({ signal }) => api<ArchiveManifest>(`${originalsPath(id)}/${original}/wacz`, { signal }),
    enabled: original !== undefined, refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0,
  });
}

export function relatedCapture(pages: ArchivePage[], baseline: ArchivePage, sameArchive: boolean) {
  const other = pages.filter(page => !sameArchive || page.number !== baseline.number);
  const sameUrl = other.filter(page => page.address_key === baseline.address_key);
  const time = Date.parse(baseline.captured_at);
  const earlier = sameUrl.filter(page => Date.parse(page.captured_at) <= time);
  const candidates = earlier.length ? earlier : sameUrl;
  return candidates.sort((a, b) => Math.abs(Date.parse(a.captured_at) - time) - Math.abs(Date.parse(b.captured_at) - time))[0];
}

export interface CaptureResponse {
  state: "captured" | "missing" | "unavailable"; status: number | null; content_type: string;
  sha256: string | null; at: string | null; url: string;
}

interface Source {
  original_id: number; title: string; filename: string; version: number; sha256: string; page: ArchivePage;
}

export interface ReportChange {
  kind: "text" | "resource" | "link_added" | "link_removed" | "payload";
  index: number;
  key: string;
  finding_id: number | null;
  title: string;
  body: string;
}

export interface Comparison {
  left: Source; right: Source;
  report_changes: ReportChange[];
  payload: { changed: boolean | null; before: CaptureResponse; after: CaptureResponse };
  text: { status: "changed" | "unchanged" | "unavailable"; partial: boolean; changes: { before: string; after: string }[]; omitted: number };
  resources: { complete: boolean; changes: { url: string; before: CaptureResponse | null; after: CaptureResponse | null }[]; omitted: number };
  links: { complete: boolean; added: string[]; removed: string[]; omitted: number };
  limitations: { before: string[]; after: string[] };
}
