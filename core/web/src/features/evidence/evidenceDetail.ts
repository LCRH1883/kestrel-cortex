import { useQuery } from "@tanstack/react-query";
import { api, type EvidenceDetail } from "@caseorg/api-client/api";

export function useEvidenceDetail(code: string, label?: string) {
  return useQuery({
    queryKey: ["evidence", code, label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${encodeURIComponent(label!)}`),
    enabled: !!label,
    refetchInterval: (q) =>
      q.state.data?.versions.some((v) => ["pending", "running"].includes(v.extraction?.status ?? "")) ? 3000 : false,
  });
}

export type DetailQuery = ReturnType<typeof useEvidenceDetail>;
