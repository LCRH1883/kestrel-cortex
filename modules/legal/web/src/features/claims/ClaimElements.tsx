import { useQuery } from "@tanstack/react-query";
import { AcceptElement } from "../analysis/ElementReview";
import { elementReviewWord, elementTree, isProposed } from "../analysis/elementReviewWords";
import { proofApi, proofKeys } from "../analysis/proof/api";
import { ClaimSection } from "./ClaimSection";

/** What has to be shown: the claim's legal elements in tree order. A proposed one can be accepted here. */
export function ClaimElements({ code, localId }: { code: string; localId: string }) {
  const elements = useQuery({ queryKey: proofKeys.elements(code, localId), queryFn: () => proofApi.elements(code, localId) });
  const rows = elementTree(elements.data ?? []);
  if (!rows.length) return null;
  const proposed = rows.some(({ row }) => isProposed(row.review_status));
  return (
    <ClaimSection title="What has to be shown" count={rows.length}
      extra={proposed && <span className="cl-meta">A checklist to review, not legal advice</span>}>
      <ul className="cl-elements" aria-label="Elements">
        {rows.map(({ row, depth }) => (
          <li key={row.id} data-depth={Math.min(depth, 3)}>
            <span className={`dot ${isProposed(row.review_status) ? "m-pending" : row.review_status === "reviewed" ? "m-ok" : "m-ring"}`} aria-hidden />
            <span className="cl-el-label">{row.label}</span>
            <span className="cl-el-state">{elementReviewWord(row.review_status)}</span>
            <AcceptElement code={code} element={row} />
          </li>
        ))}
      </ul>
    </ClaimSection>
  );
}
