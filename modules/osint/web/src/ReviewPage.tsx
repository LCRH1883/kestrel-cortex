import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { PlusOutlined, ReloadOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { MatchInbox } from "./MatchInbox";
import { ReviewQueues } from "./ReviewQueues";
import { reviewKey, reviewUrl, useReviewOverview } from "./reviewData";
import { SaveSearch } from "./SaveSearch";
import { SavedSearches } from "./SavedSearches";
import "./review.css";

export function ReviewPage({ investigation }: { investigation: Investigation }) {
  const { id } = investigation;
  const [params] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const cache = useQueryClient();
  const overview = useReviewOverview(id);
  const view = params.get("view");
  const base = reviewUrl(id);
  const refresh = () => void cache.invalidateQueries({ queryKey: reviewKey(id) });
  return <div className="reading-width review-page">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Review</h1>
      <div className="compact-actions">
        <button type="button" className="secondary" onClick={refresh} disabled={overview.isFetching}><ReloadOutlined /> Refresh</button>
        <button type="button" className="primary" onClick={() => setCreating(true)}><PlusOutlined /> New saved search</button>
      </div>
    </header>
    <nav className="section-tabs" aria-label="Review views">
      <RefLink className={!view ? "current" : undefined} to={base}>Alerts</RefLink>
      <RefLink className={view === "searches" ? "current" : undefined} to={base + "?view=searches"}>Saved searches</RefLink>
      <RefLink className={view === "queues" ? "current" : undefined} to={base + "?view=queues"}>Review queues</RefLink>
    </nav>
    {overview.isError && <Failure error={overview.error} retry={refresh} />}
    {overview.data?.pending && <p className="metadata" role="status">Checking the remaining local imports…</p>}
    {!view && overview.isSuccess && (overview.data.flags_due > 0 || overview.data.findings_due > 0) &&
      <div className="review-reminders" aria-label="Due for review">
        <strong>Due for review</strong>
        {overview.data.flags_due > 0 && <RefLink to={base + "?view=queues&queue=flags"}>
          {overview.data.flags_due} {overview.data.flags_due === 1 ? "evidence flag" : "evidence flags"}</RefLink>}
        {overview.data.findings_due > 0 && <RefLink to={base + "?view=queues&queue=pending"}>
          {overview.data.findings_due} {overview.data.findings_due === 1 ? "finding" : "findings"}</RefLink>}
      </div>}
    {view === "queues" ? <ReviewQueues id={id} /> : overview.isPending ? <p role="status">Loading searches…</p> :
      overview.isSuccess && (view === "searches" ? <SavedSearches id={id} searches={overview.data.searches} /> :
        <MatchInbox id={id} overview={overview.data} />)}
    {creating && <SaveSearch id={id} close={() => setCreating(false)} />}
  </div>;
}
