import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, type EvidenceViewCounts } from "@caseorg/api-client/api";
import { caseReading, readingKeys } from "@caseorg/api-client/reading";
import type { FacetField } from "@caseorg/ui/lists/FilterBar";
import type { ViewTab } from "@caseorg/ui/lists/ViewTabs";
import { formatDateTime } from "@caseorg/ui/time/zoneTime.ts";
import type { Side } from "./evidenceList";
import { ALL_FILES, fileTabKey, fileView, READING_TABS, shownUploads, UPLOAD_TABS, uploadName } from "./fileViews";

/**
 * Evidence › Files built-in tabs with their counts: All files, Not read, Part-read, No date yet, then the newest
 * uploads. Counts come from the server for the chosen privilege side (review/list_views.py), so they cover the whole
 * case in scope; older uploads become the "Uploads" filter field.
 */
export function useFileViews(code: string, side: Side, params: URLSearchParams, uploadCount: (id: number) => number) {
  // Reading moves pages from Not read to Part-read: recount when this person's progress changes.
  const readAt = useQuery({ queryKey: readingKeys.case(code), queryFn: () => caseReading(code), enabled: !!code })
    .dataUpdatedAt;
  const counts = useQuery({
    queryKey: ["evidence", code, { viewCounts: side, readAt }],
    queryFn: ({ signal }) => api<EvidenceViewCounts>(`proceedings/${code}/evidence-view-counts?view=${side}`, { signal }),
    enabled: !!code,
    placeholderData: keepPreviousData,
  });
  const view = fileView(params);
  const data = counts.data?.view === side ? counts.data : undefined;
  const uploads = shownUploads(data?.uploads ?? []);
  const tabUploads = uploads.slice(0, UPLOAD_TABS);
  const older = uploads.slice(UPLOAD_TABS);
  const tabs: ViewTab[] = [
    { key: ALL_FILES, label: "All files", count: data?.total },
    ...READING_TABS.map((t) => ({ key: t.key, label: t.label, count: data?.[t.key] })),
    ...tabUploads.map((u) => ({
      key: `upload:${u.id}`, label: uploadName(u, uploads), count: u.count,
      title: `Files that came in with this upload (${formatDateTime(u.created_at)})`,
    })),
  ];
  const active = fileTabKey(view, tabUploads.map((u) => u.id));
  // An upload that is not a tab (an older one, or one this side no longer shows) is a filter pill instead.
  const olderUpload = view.upload !== undefined && !tabUploads.some((u) => u.id === view.upload);
  const uploadsField: FacetField | undefined = older.length || olderUpload ? {
    key: "upload", label: "Uploads", section: "Uploads", multiple: false,
    options: older.map((u) => ({ value: String(u.id), label: uploadName(u, uploads), count: uploadCount(u.id) })),
  } : undefined;
  const tabName = tabs.find((t) => t.key === active)?.label as string | undefined;
  return { view, tabs, active, uploadsField, olderUpload, tabName, error: counts.isError };
}
