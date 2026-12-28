import { RefLink } from "@caseorg/ui/links/RefLink";
import { CitedOriginals } from "./CitedOriginals";
import { journalOutcomes, type ResearchEntry, type ResearchSummary, type SourceRecord } from "./data";
import { workUrl } from "./workData";
import "./journal.css";

export function journalRow(row: SourceRecord): row is ResearchSummary {
  return "outcome" in row;
}

export function JournalPreview({ row }: { row: ResearchSummary }) {
  return <>
    {(row.query || row.url) && <span>{row.query || row.url}</span>}
    <span className="journal-summary">
      {journalOutcomes[row.outcome]} · {row.citation_count} {row.citation_count === 1 ? "citation" : "citations"}
      {row.next_step && " · Next step recorded"}
    </span>
  </>;
}

export function JournalEntry({ id, entry }: { id: number; entry: ResearchEntry }) {
  const work = workUrl(id);
  return <>
    {entry.query && <><h3>Query or activity</h3><p className="preserve">{entry.query}</p></>}
    <h3>Outcome</h3><p>{journalOutcomes[entry.outcome]}</p>
    <h3>Research notes</h3><p className="preserve">{entry.notes || "No notes recorded."}</p>
    {entry.next_step && <>
      <h3>Next step</h3>
      <p className="preserve">{entry.next_step}</p>
      <div className="compact-actions">
        <RefLink className="button-link" to={`${work}&new=task&research=${entry.id}`}>Create task</RefLink>
        <RefLink className="button-link" to={`${work}&new=lead&research=${entry.id}`}>Create lead</RefLink>
      </div>
    </>}
    <p className="journal-work"><RefLink to={`${work}&status=all&research_id=${entry.id}`}>Linked tasks and leads</RefLink></p>
    {entry.citations.length > 0 && <CitedOriginals id={id} citations={entry.citations} />}
  </>;
}
