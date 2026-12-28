import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { displayDate, submit } from "./data";
import { originalsKey, originalsPath, originalUrl, type Original } from "./evidenceData";
import { reliabilityLabels, repeatLabels, type SourceAssessment, type SourceMatch } from "./sourceReviewData";

export function SourceReview({ id, original }: { id: number; original: Original }) {
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const base = `${originalsPath(id)}/${original.id}`;
  const key = [...originalsKey(id), original.id, "assessment"];
  const assessment = useQuery({ queryKey: key, queryFn: ({ signal }) => api<SourceAssessment>(`${base}/assessment`, { signal }) });
  const repeats = useQuery({ queryKey: [...originalsKey(id), original.id, "repeats"],
    queryFn: ({ signal }) => api<{ matches: SourceMatch[] }>(`${base}/repeats`, { signal }) });
  const save = useMutation({
    mutationFn: (values: object) => submit<SourceAssessment>(`${base}/assessment`, "PATCH", values),
    onSuccess: (updated) => {
      client.setQueryData(key, updated);
      void client.invalidateQueries({ queryKey: ["investigations", id] });
      setEditing(false);
    },
  });
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate(Object.fromEntries(new FormData(event.currentTarget)));
  }
  const current = assessment.data;
  return <section className="text-section" aria-labelledby="source-reliability">
    <div className="section-heading"><h2 id="source-reliability">Source reliability</h2>
      {assessment.isSuccess && <button type="button" className="quiet" onClick={() => { save.reset(); setEditing(true); }}>Edit assessment</button>}
    </div>
    {assessment.isPending && <p role="status">Loading assessment…</p>}
    {assessment.isError && <Failure error={assessment.error} retry={() => void assessment.refetch()} />}
    {assessment.isSuccess && <><p><strong>{reliabilityLabels[assessment.data.rating]}</strong>
      {assessment.data.updated_at && <span className="row-meta"> · {displayDate(assessment.data.updated_at)}{assessment.data.assessed_by && ` · ${assessment.data.assessed_by}`}</span>}</p>
      {assessment.data.rationale && <p className="assessment-note"><strong>Private rationale</strong> · {assessment.data.rationale}</p>}
      {assessment.data.origin && <p className="assessment-note"><strong>Common evidence origin</strong> · {assessment.data.origin}</p>}
    </>}
    <h3 className="review-subheading">Repeated evidence</h3>
    {repeats.isPending && <p role="status">Checking other originals…</p>}
    {repeats.isError && <Failure error={repeats.error} retry={() => void repeats.refetch()} />}
    {repeats.isSuccess && (repeats.data.matches.length
      ? <><p>Check these sources before treating them as independent corroboration.</p>
        <ul className="source-matches">{repeats.data.matches.map((match) => <li key={match.id}>
          <RefLink to={originalUrl(id, match.id)}>{match.title || match.filename} · v{match.version} · #{match.id}</RefLink>
          <span className="match-reasons">{match.reasons.map((reason) => repeatLabels[reason]).join(" · ")}</span>
        </li>)}</ul></>
      : <p className="muted">No matches flagged among the other readable originals.</p>)}
    {editing && current && <Dialog title="Edit source assessment" close={() => setEditing(false)} busy={save.isPending}>
      <form onSubmit={onSubmit}>
        <label>Reliability rating<select name="rating" defaultValue={current.rating} autoFocus>
          {Object.entries(reliabilityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label>Private rationale<textarea name="rationale" defaultValue={current.rationale} maxLength={2000} rows={3} /></label>
        <label>Common evidence origin<input name="origin" defaultValue={current.origin} maxLength={512} aria-describedby="common-origin-hint" /></label>
        <p id="common-origin-hint" className="field-hint">Enter the same label or URL on sources that draw from the same original account.</p>
        <p className="muted">Reports can include the rating and a shared-origin flag. Your rationale and origin label stay private.</p>
        {save.isError && <Failure error={save.error} />}
        <FormActions action="Save assessment" close={() => setEditing(false)} busy={save.isPending} />
      </form>
    </Dialog>}
  </section>;
}
