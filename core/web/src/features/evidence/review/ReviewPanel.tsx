import { useQuery } from "@tanstack/react-query";
import { Alert, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import type { ItemReview } from "../../inbox/types";
import { useEvidenceReviewExtra } from "../evidenceExtras";
import { FlagBadges } from "../FlagBadges";
import { PrivilegeSection } from "./PrivilegeSection";
import { RelevanceSection } from "./RelevanceSection";
import { RestrictionsSection } from "./RestrictionsSection";
import { DestinationsSection, FamilySection, ReviewHistory } from "./ReviewRecord";
import { useReviewActions, type ReviewItem } from "./reviewActions";
import "../dense.css";
import "../itemPanel.css";
import "./review.css";

/**
 * Private review for one item as panel sections: privilege (a simple switch, with the detailed assessment behind it),
 * restrictions, admissibility, relevance, importance and tags, family and history. The app records the decision; it
 * never makes it. With `proceeding`, history and decisions are limited to that proceeding (evidence screen).
 */
export function ReviewPanel({ headed, importance, ...item }: ReviewItem & {
  /** The item's head, with its flags, is already above the panel. */
  headed?: boolean;
  importance?: boolean;
}) {
  const { label, proceeding, acquisitionId } = item;
  const ReviewExtra = useEvidenceReviewExtra();
  const actions = useReviewActions(item);
  const query = new URLSearchParams();
  if (proceeding) query.set("proceeding", proceeding);
  if (acquisitionId) query.set("via_acquisition", String(acquisitionId));
  const review = useQuery({
    queryKey: ["item-review", label, proceeding ?? "", acquisitionId ?? 0],
    queryFn: () => api<ItemReview>(`items/${label}/review?${query}`),
  });
  const d = review.data;
  if (review.isPending) return <div className="pad"><Skeleton active /></div>;
  if (review.isError || !d) {
    return <div className="pad"><Alert type="error" showIcon title={review.error?.message ?? "Not available"} /></div>;
  }
  return (
    <>
      {!headed && (
        <div className="review-lead">
          <FlagBadges flags={d.flags} />
          <p className="note">Your private review. Notes here are never exported.</p>
        </div>
      )}
      <PrivilegeSection review={d} actions={actions} />
      <RestrictionsSection review={d} actions={actions} />
      {ReviewExtra && proceeding && <ReviewExtra key={label + proceeding} code={proceeding} label={label} />}
      <RelevanceSection review={d} actions={actions} importance={importance} />
      <FamilySection review={d} proceeding={proceeding} />
      <DestinationsSection review={d} proceeding={proceeding} />
      <ReviewHistory review={d} />
    </>
  );
}
