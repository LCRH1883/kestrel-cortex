import { StatusChip } from "@caseorg/ui/shell/parts";
import type { DisputeState, ReviewStatus } from "../api";
import { disputeLabel, reviewLabel } from "./model";

/** Review and dispute state as marks with words. `recorded` also names a plain recorded link. */
export function ReviewState({ review, dispute, recorded }: {
  review: ReviewStatus | null | undefined;
  dispute: DisputeState | null | undefined;
  recorded?: boolean;
}) {
  const disputed = dispute === "unknown" ? "Dispute not known" : disputeLabel(dispute);
  if (!review && !recorded && !disputed) return <span className="muted">—</span>;
  return (
    <span className="mp-states">
      {(review || recorded) && (
        <StatusChip tone={review === "reviewed" ? "ok" : review === "rejected" ? "bad" : "neutral"}>{reviewLabel(review)}</StatusChip>
      )}
      {disputed && <StatusChip tone={dispute === "disputed" ? "warn" : dispute === "unknown" ? "neutral" : "ok"}>{disputed}</StatusChip>}
    </span>
  );
}
