import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";

export interface MailSyncRun {
  id: number;
  account_id: number;
  account_name: string;
  status: "running" | "complete" | "failed";
  folders_done: number;
  folder_count: number;
  imported_count: number;
  skipped_count: number;
  filtered_out_count: number;
  errors: string[];
}

interface SyncRunsResponse {
  results: MailSyncRun[];
}

export const mailSyncRunsKey = ["correspondence", "sync-runs"] as const;

export function useMailSyncRuns(enabled: boolean) {
  return useQuery({
    queryKey: mailSyncRunsKey,
    queryFn: ({ signal }) => api<SyncRunsResponse>("correspondence/sync-runs", { signal }),
    enabled,
    refetchInterval: (query) => query.state.data?.results.some(({ status }) => status === "running") ? 2000 : false,
  });
}
