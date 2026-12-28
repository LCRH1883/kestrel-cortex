import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { useEvidenceAccessRefresh } from "@caseorg/core-web/features/evidence/useEvidenceAccessRefresh";
import { PopProblem } from "@caseorg/core-web/features/popout/PopProblem";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import { ClaimDetails } from "../claims/ClaimDetails";
import { briefQuery } from "../claims/ClaimWorksheet";
import "../claims/claims.css";
import "../claims/claimList.css";
import "../claims/worksheet.css";
import "@caseorg/core-web/features/popout/popContents.css";
import "@caseorg/core-web/features/popout/popPanels.css";

/** A claim's details in a window of its own: the Details tab of Claims. `id` is its label (A12). */
export default function ClaimPop({ item: { code, id: localId } }: { item: PopItem }) {
  const qc = useQueryClient();
  const brief = useQuery(briefQuery(code, localId));
  // As on the Claims screen: a change in who may see what drops what was read before.
  useEvidenceAccessRefresh(useCallback(() => {
    void qc.resetQueries({ queryKey: briefQuery(code, localId).queryKey, exact: true });
  }, [qc, code, localId]));
  const b = brief.data;
  usePopTitle(b && {
    label: <RefLink className="id" to={claimUrl(code, b.local_id)}>{b.local_id}</RefLink>,
    labelText: b.local_id,
    title: b.title,
  });
  if (brief.isError) return <PopProblem missing={`${localId} is not a claim in ${code}.`} error={brief.error} onRetry={() => void brief.refetch()} />;
  return <div className="ws-inspector pop-details"><ClaimDetails code={code} localId={localId} /></div>;
}
