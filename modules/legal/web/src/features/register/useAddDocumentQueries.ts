import { useQuery } from "@tanstack/react-query";
import { api, type EvidenceRow } from "@caseorg/api-client/api";
import { groupsApi } from "@caseorg/ui/parties/api";
import { listDocumentTypes } from "./api";

interface Options {
  code: string;
  open: boolean;
  sourceMode: "upload" | "existing" | "paper";
  prefillEvidence?: string | null;
  prefillCorrespondence?: string | null;
}

/** What "Add document to register" reads while it is open: types, party groups, the source email and the evidence. */
export function useAddDocumentQueries({ code, open, sourceMode, prefillEvidence, prefillCorrespondence }: Options) {
  const docTypes = useQuery({
    queryKey: ["document-types"],
    queryFn: () => listDocumentTypes(),
    enabled: open,
  });

  const groupsQuery = useQuery({
    queryKey: ["party-groups", code],
    queryFn: () => groupsApi.list(code),
    enabled: open && !!code,
  });

  const sourceEmailQuery = useQuery({
    queryKey: ["correspondence", code, prefillCorrespondence],
    queryFn: () =>
      api<{
        deemed_received_date?: string | null;
        deemed_received_note?: string;
        deemed_received_rolled?: boolean;
        direction?: string;
        sent_date?: string | null;
      }>(`proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(prefillCorrespondence!)}`),
    enabled: open && !!code && !!prefillCorrespondence,
  });

  const evidence = useQuery({
    queryKey: ["evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${code}/evidence?area=all`),
    enabled: open && (sourceMode === "existing" || !!prefillEvidence),
  });

  return { docTypes, groupsQuery, sourceEmailQuery, evidence };
}
