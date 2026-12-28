import { Link } from "react-router-dom";
import { AiProposalDecision, PassageDecision } from "@caseorg/core-web/features/ai/AiQuickDecision";
import type { Proposal, Snippet } from "@caseorg/core-web/features/ai/types";
import { SuggestionPane } from "../analysis/suggestions/SuggestionPane";
import { ProposalReviewPanel } from "../authorities/research/Proposals";
import { quietWhenEmpty } from "./checkWords";
import { DirectionAdvice, useAdvice } from "./DirectionAdvice";
import { aiUnsure } from "./adviceWords";
import { SuggestionChecks } from "./SuggestionChecks";
import { madeBy, type SuggestionRow } from "./suggestionWords";
import "../analysis/analysis.css";
import "../analysis/suggestions/suggestions.css";
import "./suggestionsInbox.css";

/** The right panel: each source's own way of deciding, all in one place. Also used by the AI tab's tray. */
export function Decide({ code, row, onDone, onOpenSource }: { code: string; row: SuggestionRow; onDone: () => void; onOpenSource: () => void }) {
  if (row.source === "proposal" && row.item)
    return <AiProposalDecision code={code} p={row.item as Proposal} onDone={onDone} byRule={madeBy(row) === "rule"}
      hint={(setField) => (
        <ProposalChecks code={code} row={row} p={row.item as Proposal} onUse={(role) => setField("role", role)} />
      )} />;
  if (row.source === "snippet" && row.item)
    return <PassageDecision code={code} s={row.item as Snippet} onDone={onDone}
      checks={<SuggestionChecks code={code} id={row.key} revision={(row.item as Snippet).revision} />} />;
  if (row.source === "analysis" && row.ref)
    return (
      <>
        <SuggestionPane code={code} localId={row.ref} onOpenSource={onOpenSource} />
        <p className="sgi-more">
          <Link to={row.open}>Open on its own screen</Link>
        </p>
      </>
    );
  if (row.source === "law")
    return (
      <>
        <ProposalReviewPanel code={code} params={new URLSearchParams({ prop: String(row.id), pf: "all" })} />
        <p className="sgi-more">
          <Link to={row.open}>Open in Law</Link>
        </p>
      </>
    );
  return <p className="empty-line">This suggestion can be decided on its own screen.</p>;
}

/** What might be wrong with a proposal, and below it the hint of the AI on this computer about an evidence link. */
function ProposalChecks({ code, row, p, onUse }: { code: string; row: SuggestionRow; p: Proposal; onUse: (role: string) => void }) {
  const hint = useAdvice(code, p);
  return (
    <>
      <SuggestionChecks code={code} id={row.key} byAi={madeBy(row) === "ai"} quiet={quietWhenEmpty(p.kind)} aiUnsure={aiUnsure(hint.advice)} />
      <DirectionAdvice {...hint} onUse={onUse} />
    </>
  );
}
