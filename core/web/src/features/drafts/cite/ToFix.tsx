import { LockOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useState, type ReactNode } from "react";
import { reasonLines, STATE_WORDS, wordings, type CitationRow, type DiffPart } from "./citationWords";
import { StateMark } from "./StateMark";

/** One citation: its mark, the source as a link, what was found, and the two wordings when they differ. */
export function CitationItem({ row, open, onToggle, onShow, children }: {
  row: CitationRow;
  open: boolean;
  onToggle: () => void;
  /** Show the place in the draft. */
  onShow?: (row: CitationRow) => void;
  /** What can be changed in the draft: shown with the words. */
  children?: ReactNode;
}) {
  const fix = row.state !== "checked";
  const { draft, source } = wordings(row);
  const compare = source.length > 0 && (row.state === "mismatch" || row.reason === "negation_left_out");
  const mono = row.kind === "case" || row.kind === "legislation" ? undefined : "mono";
  const noSource = row.state === "needs_source";
  // The source's words are only offered beside both wordings; the page or a source can be changed without them.
  const elsewhere = row.fixes.length > 0 && !row.fixes.includes("use_source_words");
  return (
    <li className="cite-item" tabIndex={-1} data-state={row.state}>
      <StateMark state={row.state} silent={fix && row.state !== "to_check"} />
      <div className="cite-item-body">
        <div className="cite-item-head">
          {noSource || !row.label ? (
            <span>{STATE_WORDS[row.state]}</span>
          ) : row.open_url ? (
            <RefLink to={row.open_url} title="Open the place cited"><span className={mono}>{row.label}</span></RefLink>
          ) : (
            <span className={mono}>{row.label}</span>
          )}
          {row.page_label && <span className="muted">{row.page_label}</span>}
          {row.not_for_court && <span className="muted cite-lock"><LockOutlined aria-hidden /> Not for court</span>}
        </div>
        {row.title && <div className="cite-item-title">{row.title}</div>}
        {row.cited_as && <div className="cite-item-title">Cited as {row.cited_url ? <RefLink to={row.cited_url}>{row.cited_as}</RefLink> : row.cited_as}</div>}
        {noSource && <div className="cite-item-title">{row.paragraph_text}</div>}
        {row.state === "mismatch" && <div className="cite-item-note">Quote does not match</div>}
        {reasonLines(row).map((text) => <div key={text} className="cite-item-note">{text}</div>)}
        {compare && open && (
          <div className="cite-compare">
            <Wording label="Your draft" parts={draft} />
            <Wording label="The source" parts={source} />
          </div>
        )}
        {!compare && open && fix && row.draft_words && !noSource && <div className="cite-compare"><Wording label="Your draft" parts={draft} /></div>}
        {(open || elsewhere) && children}
        <div className="cite-item-actions">
          {fix && (row.draft_words && !noSource) && (
            <button type="button" className="cite-act" aria-expanded={open} onClick={onToggle}>{open ? "Hide the words" : "Show the words"}</button>
          )}
          {row.newer && <RefLink to={row.newer.open_url}>Open version {row.newer.version}</RefLink>}
          {onShow && row.kind !== "unavailable" && <button type="button" className="cite-act" onClick={() => onShow(row)}>Show in draft</button>}
        </div>
      </div>
    </li>
  );
}

const LONG = 330; // characters: about six lines in the panel

function Wording({ label, parts }: { label: string; parts: DiffPart[] }) {
  const [all, setAll] = useState(false);
  const long = parts.reduce((n, p) => n + p.text.length, 0) > LONG;
  return (
    <div>
      <div className="cite-item-note">{label}</div>
      <div className={`cite-words${long && !all ? " is-cut" : ""}`}>
        {parts.map((p, i) => (p.kind === "same" ? <span key={i}>{p.text} </span> : <span key={i}><mark className="cite-diff">{p.text}</mark> </span>))}
      </div>
      {long && <button type="button" className="cite-act" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show less" : "Show all"}</button>}
    </div>
  );
}
