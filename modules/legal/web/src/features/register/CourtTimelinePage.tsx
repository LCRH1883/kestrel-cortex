import { useParams } from "react-router-dom";
import { CourtProcessTimeline } from "./CourtProcessTimeline";

/**
 * Court case → Court timeline: the court process (filings, amendments, service, deliveries, hearings and orders),
 * with the next court date in the strip above the list. What happened, from the evidence, is Chronology → List.
 */
export function CourtTimelinePage() {
  const { code = "" } = useParams();
  return <CourtProcessTimeline key={code} code={code} />;
}
