import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { api } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";

interface HistoryPage {
  runs: { id: string; created: string; count: number }[];
  next: string | null;
}

export function DocumentHistory({ code, operation, selected, onOpen }: {
  code: string; operation: "statements" | "mentions"; selected: string; onOpen: (id: string) => void;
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
  return <PanelSection title={isScan ? "Recent scans" : "Recent runs"}>
    {runs.map((run) => <ListRow key={run.id} selected={run.id === selected}
      title={new Date(run.created).toLocaleString()}
      secondary={`${run.count} ${run.count === 1 ? "document" : "documents"}`}
      onClick={() => onOpen(run.id)} />)}
    {isScan && history.isSuccess && !runs.length && <div className="an-pad muted">No name and date scans yet.</div>}
    {history.error && <Alert type="error" title={history.error.message} action={
      <Button size="small" onClick={() => void history.refetch()}>Refresh</Button>
    } />}
    {history.hasNextPage && <div className="an-pad">
      <Button size="small" loading={history.isFetchingNextPage} disabled={history.isFetching}
        onClick={() => void history.fetchNextPage()}>{isScan ? "Older scans" : "Older runs"}</Button>
    </div>}
  </PanelSection>;
}
