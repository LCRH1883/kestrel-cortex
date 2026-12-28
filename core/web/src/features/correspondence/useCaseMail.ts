import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import { filterParams, type CorrFilters } from "./listView";
import { includeLinkedMessage, newestVisibleMessage } from "./sections";
import type { MessagePage } from "./types";

/** The case's messages for the list's filters, page by page, and the open one wherever it is. */
export function useCaseMail(code: string, filters: CorrFilters, label: string | undefined, isMessage: boolean, hidden: string[],
  /** Only these messages (the app's own filter); undefined for all. */
  only?: string[]) {
  const navigate = useNavigate();
  const onlyKey = only?.slice(0, 500).join(",");
  const params = useMemo(() => {
    const p = new URLSearchParams(filterParams(filters));
    if (onlyKey !== undefined) p.set("labels", onlyKey);
    return p.toString();
  }, [filters, onlyKey]);

  const list = useInfiniteQuery({
    queryKey: ["correspondence", code, "list", params],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => {
      const query = new URLSearchParams(params);
      query.set("attached_letters", "1");
      query.set("sort", "-sent");
      if (pageParam) query.set("offset", String(pageParam));
      return api<MessagePage>(`proceedings/${code}/correspondence?${query}`, { signal });
    },
    getNextPageParam: (page) => {
      const next = page.offset + page.results.length;
      return page.results.length && next < page.count ? next : undefined;
    },
  });
  const rows = list.data?.pages.flatMap((page) => page.results) ?? [];
  const first = list.data?.pages[0];

  // Open the newest message of the open tab when the case's correspondence is entered without one, once per case
  // (the list reached afterwards, e.g. with ← All, is left alone). The list is newest first, so it is on the first page.
  const settled = useRef<string>(undefined);
  const firstPage = !params ? first : undefined;
  useEffect(() => {
    if (label) settled.current = code;
    if (settled.current === code || !firstPage?.results.length) return;
    settled.current = code;
    const newest = newestVisibleMessage(firstPage.results, hidden);
    if (newest) navigate(correspondenceUrl(code, newest.label), { replace: true });
  }, [label, code, firstPage, navigate, hidden]);

  // A link may point beyond the loaded pages or to a letter excluded by server filters.
  const wanted = isMessage ? label : undefined;
  const loaded = rows.find((r) => r.label === wanted);
  const lookup = useQuery({
    queryKey: ["correspondence", code, "selected", wanted],
    queryFn: ({ signal }) => api<MessagePage>(
      `proceedings/${code}/correspondence?label=${encodeURIComponent(wanted!)}&limit=1&attached_letters=1`, { signal }),
    enabled: !!wanted && list.isSuccess && !loaded,
  });
  const selected = loaded ?? lookup.data?.results.find((r) => r.label === wanted);
  return {
    list, rows, selected, lookup,
    /** The loaded messages, with the open one when it lies beyond them. */
    listed: includeLinkedMessage(rows, selected, !!params),
    filtered: !!params,
    total: first?.count,
    notice: first?.notice,
    type: first?.filter_type || filters.type,
  };
}
export type CaseMail = ReturnType<typeof useCaseMail>;
