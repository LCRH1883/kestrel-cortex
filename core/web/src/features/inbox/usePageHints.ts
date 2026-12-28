import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { suggestedCases, type PageHints } from "./caseHintWords";

/**
 * The suggested case of each message on the visible page of To file. Asked for after the list is drawn, so the list
 * never waits for it. No AI reads the messages.
 */
export function usePageHints(enabled: boolean) {
  const [idKey, setIdKey] = useState("");
  const onPage = useCallback((ids: number[]) => setIdKey([...ids].sort((a, b) => a - b).join(",")), []);
  const hints = useQuery({
    queryKey: ["inbox", "case-hints", "each", idKey],
    queryFn: ({ signal }) => api<PageHints>(`inbox/case-hints?each=1&ids=${idKey}`, { signal }),
    enabled: enabled && !!idKey,
    staleTime: 30_000,
    placeholderData: keepPreviousData, // the rows that stay keep their answer while a filed one leaves the list
  });
  const each = enabled ? hints.data?.each : undefined;
  return {
    /** Tell it which messages the page shows. */
    onPage,
    /** What a row says: its cases, nothing found (null), or not known yet (undefined). */
    of: (id: number) => {
      const hint = each?.[id];
      return hint ? suggestedCases(hint) ?? null : undefined;
    },
    failed: enabled && hints.isError && !hints.isFetching,
    loading: enabled && hints.isFetching,
    retry: () => void hints.refetch(),
  };
}
export type RowHints = ReturnType<typeof usePageHints>;
