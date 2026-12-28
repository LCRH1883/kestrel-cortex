import { ListRow } from "@caseorg/ui/shell/parts";
import type { PartyAnswers } from "../types";
import { answerWords, type OutlineEntry } from "./answers";

/** The pleading's Parts and headings: choosing one goes to it in the list. */
export function ParagraphOutline({ outline, activeId, party, unit, total, onGo }: {
  outline: OutlineEntry[];
  activeId: number | null;
  /** The party whose answers are counted; null while none is recorded, and then no count is shown. */
  party: PartyAnswers | null;
  unit: string;
  total: number;
  onGo: (id: number) => void;
}) {
  const words = party && total > 0 ? answerWords(party, unit, total) : null;
  return (
    <div className="para-outline">
      <nav className="para-outline-list" aria-label="In this pleading">
        {outline.map((part) => {
          const inHeading = part.headings.some((h) => activeId !== null && h.ids.includes(activeId));
          return (
            <div key={part.id}>
              <ListRow title={<span className="para-outline-part"><strong title={part.title}>{part.title}</strong><span className="muted">{part.range}</span></span>} onClick={() => onGo(part.id)}
                selected={activeId !== null && !inHeading && part.ids.includes(activeId)} />
              {part.headings.map((h) => (
                <div key={h.id} className="para-outline-heading">
                  <ListRow title={h.title} trailing={<span className="num">{h.range.replace("¶ ", "")}</span>}
                    onClick={() => onGo(h.id)} selected={activeId !== null && h.ids.includes(activeId)} />
                </div>
              ))}
            </div>
          );
        })}
      </nav>
      {party && words && (
        <div className="para-outline-foot" title="Answers recorded in this app">
          <strong>{words.title}</strong>
          <span className="progress-thin">
            <progress className="para-progress" value={party.answered} max={total} aria-label={words.title} />
            {Math.round((party.answered / total) * 100)}%
          </span>
          {words.rest.length > 0 && <div className="muted">{words.rest.map((line) => <div key={line}>{line}</div>)}</div>}
        </div>
      )}
    </div>
  );
}
