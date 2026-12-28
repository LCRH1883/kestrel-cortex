import { RefLink } from "@caseorg/ui/links/RefLink";
import { passageText } from "@caseorg/viewers/pdf/cite";

export interface CombinedPassage {
  anchor_id: number;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
  adds: string;
  author: string;
  date: string | null;
  label: string;
  version: number;
  locator_label: string;
  reader_url: string;
  needs_evidence_copy: boolean;
}

export interface Combination {
  passages: CombinedPassage[];
}

/** Each passage of a combined match, with its own citation and what it adds. */
export function PassageParts({ passages }: { passages: CombinedPassage[] }) {
  return <ul className="cl-note" aria-label="Passages in this match">
    {passages.map((passage) => <li key={passage.anchor_id}>
      <RefLink to={passage.reader_url}>{passage.label} v{passage.version} · {passage.locator_label}</RefLink>
      {[passage.author, passage.date].filter(Boolean).map((part) => ` · ${part}`)}
      {passage.adds && ` · ${passage.adds}`}
      {passage.needs_evidence_copy && " · Not yet an evidence copy"}
      <blockquote className="quote cl-q">{passageText(passage)}</blockquote>
    </li>)}
  </ul>;
}

/** Passages from more than one document. For reading only: nothing here can be accepted as a link. */
export function AcrossDocuments({ combinations }: { combinations: Combination[] }) {
  return <section aria-label="Passages to read together">
    <strong>Read together</strong>
    <p className="cl-note">AI suggestion, check it. These come from different documents, so they cannot be accepted as one link. Check how they connect, and link each passage on its own.</p>
    {combinations.map((row) => <article className="cl-row" key={row.passages.map((p) => p.anchor_id).join("-")}>
      <PassageParts passages={row.passages} />
    </article>)}
  </section>;
}
