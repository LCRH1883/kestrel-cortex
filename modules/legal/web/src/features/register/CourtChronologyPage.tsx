import { Navigate, useParams, useSearchParams } from "react-router-dom";
import { ChronologyPage } from "@caseorg/core-web/features/chronology/ChronologyPage";
import { courtTimelineUrl } from "@caseorg/ui/links/urls";
import { useChronologyAiJobs } from "../analysis/suggestions/FindJobs";

/**
 * Chronology → List: what happened, from the evidence (ChronologyPage). The court process has its own screen,
 * Court case → Court timeline (CourtTimelinePage); the old ?lane=court address goes there.
 */
export function CourtChronologyPage() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  // The ✦ AI view's jobs, as on the Timeline: for the event open in the list, else for the chronology.
  useChronologyAiJobs(code, { event: Number(params.get("event")) || undefined });
  if (params.get("lane") === "court") return <Navigate replace to={courtTimelineUrl(code)} />;
  return <ChronologyPage />;
}
