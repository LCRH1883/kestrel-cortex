import { RefLink } from "@caseorg/ui/links/RefLink";
import { originalUrl } from "./evidenceData";
import type { Assessment, FindingOption } from "./hypothesisData";
import { citationLabel, findingUrl } from "./reportData";
import { RepeatedCitations } from "./RepeatedCitations";
import { reliabilityLabels } from "./sourceReviewData";

export function FindingEvidence({ id, finding, newTab }: { id: number; finding: FindingOption; newTab?: boolean }) {
  return <div className="hypothesis-evidence">
    <strong><RefLink to={findingUrl(id, finding.id)} newTab={newTab}>{finding.title}</RefLink></strong>
    <details>
      <summary>Finding details · Confidence {finding.confidence}</summary>
      <p className="preserve">{finding.body}</p>
      {finding.rationale && <p className="preserve">{finding.rationale}</p>}
      {finding.review_date && <p>Review date · <time dateTime={finding.review_date}>{finding.review_date}</time></p>}
    </details>
    <ul className="citation-list">{finding.citations.map(cite => <li key={cite.anchor_id}>
      <RefLink to={originalUrl(id, cite.original_id, cite.anchor_id)} newTab={newTab}>
        {cite.filename} · {cite.locator}
      </RefLink>
      <span className="match-reasons">
        {cite.capture_side ? citationLabel(cite) : `Source ${cite.role} this finding`} · Reliability {reliabilityLabels[cite.reliability]}
      </span>
    </li>)}</ul>
    <RepeatedCitations id={id} repeats={finding.repeats} files={finding.citations} newTab={newTab} />
  </div>;
}

export function ChangedFinding({ id, link, newTab }: { id: number; link: Assessment; newTab?: boolean }) {
  if (!link.changed) return null;
  return <div className="hypothesis-change">
    <strong>Review needed</strong>
    <p>The finding or its evidence changed after this assessment.</p>
    {link.previous_sources.length > 0 && <>
      <p>Previously cited</p>
      {link.previous_sources.map(cite =>
        <RefLink key={cite.anchor_id} to={originalUrl(id, cite.original_id, cite.anchor_id)} newTab={newTab}>
          {cite.filename} · {cite.locator}
        </RefLink>)}
    </>}
  </div>;
}
