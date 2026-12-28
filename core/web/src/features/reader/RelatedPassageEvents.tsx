import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { timelineUrl, type Timeline } from "../chronology/types";
import { passageEvents } from "./passageEvents";

export function RelatedPassageEvents({ code, anchors }: { code: string; anchors: ReadonlySet<number> }) {
  const [expanded, setExpanded] = useState(false);
  const path = timelineUrl(code);
  const timeline = useQuery({
    queryKey: ["chronology", code, path],
    queryFn: ({ signal }) => api<Timeline>(path, { signal, cache: "no-store" }),
    enabled: expanded,
    staleTime: 0,
    refetchOnWindowFocus: "always",
  });
  const related = expanded && timeline.isSuccess && !timeline.isFetching && timeline.data.proceeding === code
    ? passageEvents(timeline.data.events, code, anchors)
    : [];
  return <details className="rd-events" onToggle={(event) => setExpanded(event.currentTarget.open)}>
    <summary>Related events</summary>
    {expanded && (
      timeline.isError ? <span role="alert">Could not load related events.</span>
        : timeline.isPending || timeline.isFetching ? <span role="status">Loading related events…</span>
        : related.length ? <ul>{related.map((event) => (
          <li key={event.id}>
            <RefLink to={chronologyEventUrl(code, event.id)}>{event.description}</RefLink>
            {" · "}{event.date_label}
          </li>
        ))}</ul>
        : <span className="muted">No events cite this passage.</span>
    )}
  </details>;
}
