import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@caseorg/api-client/api";
import { mayHaveMoreRows } from "./inboxQueues";
import type { InboxResponse } from "./types";

/** The Inbox's rows for one query. The open item is fetched on its own when the list was cut off before it. */
export function useInboxData(query: string, selectedId: number | null, checks: string[] = []) {
  const inbox = useQuery({
    queryKey: ["inbox", query],
    queryFn: ({ signal }) => api<InboxResponse>(`inbox?${query}`, { signal }),
    refetchInterval: (q) =>
      q.state.data?.results.some((r) => ["queued", "running"].includes(r.processing?.status ?? "")) ? 3000 : false,
  });
  const data = inbox.data;
  // The inbox endpoint caps the list at 1,000. Keep the same scope and filters for a linked item.
  const mayHaveMore = !!data && mayHaveMoreRows(data.results.length, checks);
  const beyondLimit = useQuery({
    queryKey: ["inbox", query, "selected", selectedId],
    queryFn: ({ signal }) => api<InboxResponse>(`inbox?${query}&item_id=${selectedId}`, { signal }),
    enabled: !!selectedId && mayHaveMore && !data.results.some((r) => r.id === selectedId),
  });
  const source = useMemo(() => {
    const loaded = data?.results ?? [];
    const extra = beyondLimit.data?.results.find((r) => r.id === selectedId);
    return extra && mayHaveMore && !loaded.some((r) => r.id === selectedId) ? [extra, ...loaded] : loaded;
  }, [data, beyondLimit.data, selectedId, mayHaveMore]);
  return { data, source, loading: inbox.isPending, looking: beyondLimit.isFetching, error: inbox.error, refetch: inbox.refetch };
}
