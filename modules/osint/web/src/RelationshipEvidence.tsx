import { RefLink } from "@caseorg/ui/links/RefLink";
import { entityUrl, type Relationship } from "./entityData";
import { CitedOriginals } from "./CitedOriginals";
import { RelationshipEvents } from "./EvidenceBacklinks";
import { newTimelineUrl } from "./timelineData";

export function RelationshipEvidence({ id, relationship: r }: { id: number; relationship: Relationship }) {
  return <>
    <div className="relation-direction"><RefLink to={entityUrl(id, r.source.id)}>{r.source.label} · #{r.source.id}</RefLink>
      <strong>→ {r.kind} →</strong><RefLink to={entityUrl(id, r.target.id)}>{r.target.label} · #{r.target.id}</RefLink></div>
    {r.within_same_entity && <p className="repeat-notice">These records currently resolve to the same entity.</p>}
    <p className="metadata">Confidence · {r.confidence}</p>{r.note && <p className="preserve">{r.note}</p>}
    <CitedOriginals id={id} citations={r.citations} />
    <p className="compact-actions"><RefLink to={newTimelineUrl(id, { relationship: r.id })}>Add timeline event</RefLink></p>
    <RelationshipEvents id={id} relationship={r.id} />
  </>;
}
