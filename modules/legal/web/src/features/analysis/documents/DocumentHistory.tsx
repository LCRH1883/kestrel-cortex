import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button, Spin } from "antd";
import type { ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

interface HistoryPage {
  runs: { id: string; created: string; count: number }[];
  next: string | null;
}

/** The runs of one kind, newest first; choosing one opens its rows. `empty` shows when there are none. */
export function DocumentHistory({ code, operation, title, empty, onOpen }: {
  code: string; operation: "statements" | "mentions"; title: string; empty: ReactNode; onOpen: (id: string) => void;
}) {
  const isScan = operation === "mentions";
  const history = useInfiniteQuery({
    queryKey: ["documentJobs", code, operation],
    initialPageParam: "",
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams({ operation });
      if (pageParam) query.set("before", pageParam);
      return api<HistoryPage>(`proceedings/${encodeURIComponent(code)}/intelligence/jobs/history?${query}`);
    },
    getNextPageParam: (page) => page.next ?? undefined,
  });
  const runs = history.data?.pages.flatMap((page) => page.runs) ?? [];
  return <PanelSection title={title}>
    {history.isPending && <Spin />}
    {runs.map((run) => <ListRow key={run.id} title={formatDateTime(run.created)}
      meta={`${run.count} ${run.count === 1 ? "document" : "documents"}`} onClick={() => onOpen(run.id)} />)}
    {history.isSuccess && !runs.length && <div className="di-empty">{empty}</div>}
    {history.error && <Alert type="error" title={history.error.message} action={
      <Button size="small" onClick={() => void history.refetch()}>Refresh</Button>
    } />}
    {history.hasNextPage && <div className="an-pad">
      <Button size="small" loading={history.isFetchingNextPage} disabled={history.isFetching}
        onClick={() => void history.fetchNextPage()}>{isScan ? "Older scans" : "Older runs"}</Button>
    </div>}
  </PanelSection>;
}
