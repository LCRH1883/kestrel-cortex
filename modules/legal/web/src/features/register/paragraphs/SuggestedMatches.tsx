import type { ProceedingParty } from "@caseorg/api-client/api";
import { CheckOutlined, CloseOutlined } from "@caseorg/ui/icons";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { Button, Select } from "antd";
import type { MatchSuggestion, SuggestedResponseStance } from "../types";
import { STANCES } from "./answerOptions";

export interface SuggestionEntry {
  key: string;
  data: MatchSuggestion;
  respondingPartyId?: number | null;
  stance?: SuggestedResponseStance;
}

/** Matches worked out on this computer, waiting for a decision. Nothing is linked until Apply is pressed. */
export function SuggestedMatches({ suggestions, version, parties, applyingKey, onEdit, onApply, onDismiss, onClose }: {
  suggestions: SuggestionEntry[];
  parties: ProceedingParty[];
  version: number;
  applyingKey: string | null;
  onEdit: (entry: SuggestionEntry) => void;
  onApply: (entry: SuggestionEntry) => void;
  onDismiss: (key: string) => void;
  onClose: () => void;
}) {
  return (
    <section className="para-suggest" aria-label="Suggested matches">
      <header className="para-suggest-head">
        <strong>Suggested matches</strong>
        <span className="muted">{suggestions.length} waiting · Check each match before applying it.</span>
        <Button size="small" type="text" icon={<CloseOutlined aria-hidden />} onClick={onClose}>Close</Button>
      </header>
      {suggestions.length === 0 && <p className="muted">No matches are waiting for version {version}.</p>}
      <ul className="court-lines">
        {suggestions.map((entry) => {
          const s = entry.data;
          const claim = s.kind === "claim_link";
          return (
            <li key={entry.key} className="para-suggest-item">
              <div className="cell2">
                <span className="cell2-main">
                  {s.source_paragraph_label}{" → "}
                  {claim
                    ? <><span className="mono">{s.claim_local_id ?? "New claim"}</span>{s.claim_summary ? ` ${s.claim_summary}` : ""}</>
                    : <>{s.target_family_title ?? "Pleading"}{s.target_paragraph_labels?.length ? ` · ${s.target_paragraph_labels.join(", ")}` : ""}</>}
                </span>
                {s.quoted_passage && <span className="para-serif">“{s.quoted_passage}”</span>}
                {s.reason && !s.reason.startsWith("Refers to ") && <span className="cell2-sub">{s.reason}</span>}
                {!!s.target_passages?.length && (
                  <details className="para-match-words">
                    <summary>Preview matched {s.target_passages.length === 1 ? "paragraph" : "paragraphs"} · version {s.target_version_number}</summary>
                    {s.target_passages.map((text, i) => (
                      <p key={s.target_paragraph_ids?.[i]}><strong>{s.target_paragraph_labels?.[i]}</strong> {text}</p>
                    ))}
                  </details>
                )}
                <span><StatusChip tone={s.confidence === "high" ? "ok" : "warn"}>
                  {s.confidence === "high" ? "High" : "Medium"} confidence in the match
                </StatusChip></span>
                {!claim && <div className="para-suggest-answer">
                  <PartySelect size="small" label="Responding party" placeholder="Choose responding party"
                    parties={parties} value={entry.respondingPartyId} disabled={applyingKey !== null}
                    onChange={(respondingPartyId) => onEdit({ ...entry, respondingPartyId })} />
                  <Select size="small" aria-label="Position" placeholder="Choose position" options={STANCES}
                    value={entry.stance} disabled={applyingKey !== null}
                    onChange={(stance: SuggestedResponseStance) => onEdit({ ...entry, stance })} />
                </div>}
              </div>
              <div className="para-suggest-actions">
                <Button size="small" icon={<CheckOutlined aria-hidden />} loading={applyingKey === entry.key}
                  disabled={!s.review_key || applyingKey !== null || (!claim && (!entry.stance || !entry.respondingPartyId))}
                  onClick={() => onApply(entry)}>
                  Apply
                </Button>
                <Button size="small" type="text" disabled={applyingKey === entry.key} onClick={() => onDismiss(entry.key)}>Dismiss</Button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
