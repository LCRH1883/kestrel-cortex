import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { linkedCasesApi, sharedEvidenceKey, type SharedShow } from "@caseorg/api-client/linkedCases";

interface View {
  link?: number;
  show: SharedShow;
  page: number;
  label: string | null;
}
const START: View = { show: "all", page: 1, label: null };

/** The evidence in both cases of the chosen link, with the list's filter, page and chosen row. Another link starts afresh. */
export function useSharedEvidence(code: string, link: number | undefined) {
  const [held, setHeld] = useState<View>(START);
  const view = held.link === link ? held : START;
  const change = (next: Partial<View>) => setHeld({ ...view, ...next, link });
  // Read fresh each time: what the other case may see, and both cases' links, change elsewhere.
  const query = useQuery({
    queryKey: sharedEvidenceKey(code, link, view.show, view.page),
    queryFn: () => linkedCasesApi.shared(code, link!, view.show, view.page),
    enabled: link !== undefined,
    staleTime: 0,
  });
  const last = query.data ? Math.max(1, Math.ceil(query.data.total / query.data.page_size)) : view.page;
  if (view.page > last) change({ page: last }); // the list became shorter
  return {
    query,
    show: view.show,
    page: view.page,
    row: query.data?.rows.find((r) => r.label === view.label) ?? null,
    setShow: (show: SharedShow) => change({ show, page: 1 }),
    setPage: (page: number) => change({ page }),
    choose: (label: string | null) => change({ label }),
  };
}
export type SharedEvidenceView = ReturnType<typeof useSharedEvidence>;
