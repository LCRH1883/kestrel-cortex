import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import {
  evidenceFlagKey, evidenceFlagsPath, FLAG_PAGE_SIZE, type EvidenceFlag, type FlagChange, type FlagFilters, type FlagPage,
} from "./evidenceFlags";

export const evidenceFlagsKey = (code: string) => ["evidence-flags", code] as const;

export function useEvidenceFlagCount(code: string) {
  return useQuery({
    queryKey: [...evidenceFlagsKey(code), "count"],
    queryFn: async ({ signal }) => {
      const { count } = await api<FlagPage>(evidenceFlagsPath(code, { page_size: 1 }), { signal });
      return count;
    },
  });
}

export function useEvidenceFlagPage(code: string, filters: FlagFilters, page: number) {
  const criteria = evidenceFlagsPath(code, filters);
  return useQuery({
    queryKey: [...evidenceFlagsKey(code), "page", criteria, page],
    queryFn: ({ signal }) => api<FlagPage>(evidenceFlagsPath(code, { ...filters, page, page_size: FLAG_PAGE_SIZE }), { signal }),
    placeholderData: (previous, query) => query?.queryKey[3] === criteria ? previous : undefined,
  });
}

/** Batch file ratings for the list, or load all the passage ratings for a single reader source. */
export function useEvidenceFlagBatch(code: string, filters: Pick<FlagFilters, "kind" | "label">, enabled = true) {
  return useQuery({
    queryKey: [...evidenceFlagsKey(code), "batch", filters],
    queryFn: async ({ signal }) => {
      const flags: EvidenceFlag[] = [];
      for (let page = 1; ; page += 1) {
        const path = evidenceFlagsPath(code, { ...filters, page, page_size: 100 });
        const { results, count } = await api<FlagPage>(path, { signal });
        flags.push(...results);
        if (flags.length >= count || !results.length) return flags;
      }
    },
    enabled,
  });
}

export function useSaveImportance(code: string, label: string, anchorId: number | null,
  onSaved: (patch: Pick<FlagChange, "importance" | "note">) => void) {
  const qc = useQueryClient();
  const mutationKey = [...evidenceFlagsKey(code), "save", evidenceFlagKey(label, anchorId)];
  const change = useMutation({
    mutationKey,
    mutationFn: (patch: Pick<FlagChange, "importance" | "note">) => api<unknown>(evidenceFlagsPath(code), {
      method: "POST", body: JSON.stringify({ label, anchor_id: anchorId, ...patch }),
    }),
    onSuccess: async (_response, patch) => {
      await qc.invalidateQueries({ queryKey: evidenceFlagsKey(code) });
      onSaved(patch);
    },
  });
  const busy = useIsMutating({ mutationKey, exact: true }) > 0;
  function save(patch: Pick<FlagChange, "importance" | "note">) {
    if (!qc.isMutating({ mutationKey, exact: true })) change.mutate(patch);
  }
  return { save, busy, error: change.error, reset: change.reset };
}
