import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { entitiesPath, entityLabel, entityUrl, type Candidate, type Decision, type Entity, type EntityDetail } from "./entityData";
import { EntityEvidence } from "./EntitySources";
import { EntitySearch } from "./EntitySearch";

function Comparison({ id, entity, other }: { id: number; entity: Entity; other: Candidate }) {
  const cache = useQueryClient();
  const [reason, setReason] = useState("");
  const review = useMutation({
    mutationFn: (decision: "accept" | "reject") => submit<Decision>(entitiesPath(id) + "/" + entity.id + "/matches", "POST",
      { other_id: other.entity.id, decision, reason: reason.trim() }),
    onSuccess: () => cache.invalidateQueries({ queryKey: ["investigations", id] }),
  });
  const sameKind = entity.kind === other.entity.kind;
  return <section className="text-section comparison">
    <h2>Compare records</h2>
    <div className="entity-pair">{[entity, other.entity].map(record => <section key={record.id} className="comparison-record">
      <h3><RefLink to={entityUrl(id, record.id)}>{record.label}</RefLink></h3>
      <EntityEvidence entity={record} id={id} />
    </section>)}</div>
    {other.reasons.length > 0 && <p>{other.reasons.join(" · ")}</p>}
    {other.identifier_conflict && <p className="repeat-notice">The identifiers conflict. Check the original evidence before confirming a match.</p>}
    {!sameKind && <p className="repeat-notice">Only records of the same entity type can be matched.</p>}
    <label>Decision reason (optional)<textarea value={reason} rows={2} maxLength={500} onChange={e => setReason(e.target.value)} /></label>
    <div className="compact-actions"><button className="primary" disabled={!sameKind || review.isPending} onClick={() => review.mutate("accept")}>Confirm match</button>
      <button className="secondary" disabled={review.isPending} onClick={() => review.mutate("reject")}>Keep separate</button>
      <RefLink to={entityUrl(id, entity.id)}>Close comparison</RefLink></div>
    {review.isError && <Failure error={review.error} />}
  </section>;
}

export function EntityMatching({ id, data, compare }: { id: number; data: EntityDetail; compare: number }) {
  const { entity, decisions } = data;
  const [manual, setManual] = useState(0);
  const cache = useQueryClient();
  const undo = useMutation({
    mutationFn: (decision: number) => submit<Decision>(entitiesPath(id) + "/" + entity.id + "/matches/" + decision + "/undo", "POST", {}),
    onSuccess: () => cache.invalidateQueries({ queryKey: ["investigations", id] }),
  });
  const reviewUrl = (other: number) => entityUrl(id, entity.id) + "&compare=" + other;
  const compared = data.candidates.find(c => c.entity.id === compare);
  const alreadyReviewed = decisions.some(d => !d.undone_at && [d.left_id, d.right_id].includes(entity.id) && [d.left_id, d.right_id].includes(compare));
  return <>
    {compare > 0 && compared && !alreadyReviewed && <Comparison key={compare} id={id} entity={entity} other={compared} />}
    {compare > 0 && alreadyReviewed && <p role="status" className="saved-feedback">Decision recorded. <RefLink to={entityUrl(id, entity.id)}>Return to entity</RefLink></p>}
    {!compare && <section className="text-section"><h2>Suggested matches</h2>
      {data.candidates.length ? <ul className="entity-items">{data.candidates.map(c => <li key={c.entity.id}>
        <RefLink to={reviewUrl(c.entity.id)}>{entityLabel(c.entity)}</RefLink>
        <span className="match-reasons">{c.reasons.join(" · ")}{c.identifier_conflict && " · Conflicting identifiers"}</span>
      </li>)}</ul> : <p className="muted">No suggested matches.</p>}
      <details className="manual-compare"><summary>Compare another entity</summary>
        <EntitySearch id={id} value={manual} label="Comparison record" onChange={setManual} omit={entity.id} />
        {manual > 0 && <RefLink className="button-link" to={reviewUrl(manual)}>Compare selected records</RefLink>}
      </details>
    </section>}
    {decisions.length > 0 && <section className="text-section"><h2>Match history</h2>
      <ul className="history-list">{decisions.map(d => <li key={d.id}>
        <div><strong>{d.decision === "accept" ? "Confirmed match" : "Kept separate"}</strong>{d.undone_at && " · Undone"}
          <p><RefLink to={entityUrl(id, d.left_id)}>Record #{d.left_id}</RefLink>{" and "}<RefLink to={entityUrl(id, d.right_id)}>Record #{d.right_id}</RefLink>
            {" · "}<time dateTime={d.created_at}>{new Date(d.created_at).toLocaleString()}</time></p>
          {d.reason && <p>{d.reason}</p>}
          {!d.undone_at && d.effective === false && <p>Needs review · a keep-separate decision blocks this match.</p>}
        </div>
        {!d.undone_at && <button className="secondary" disabled={undo.isPending} onClick={() => undo.mutate(d.id)}>Undo decision</button>}
      </li>)}</ul>{undo.isError && <Failure error={undo.error} />}
    </section>}
  </>;
}
