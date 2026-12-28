import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { CourtEdgeSection } from "../court/CourtView";
import { directionWord } from "../forms/common";
import { groupKindLabel, REVIEW_TEXT, shorten } from "../mutations";
import type { ProofEdge } from "../types";
import { KIND_WORD, nameOf, type Ctx } from "./context";

function edgeSentence(e: ProofEdge, s: string, t: string): string {
  switch (e.kind) {
    case "PREMISE": {
      const g = e.group;
      if (!g) return `${s} is a premise of ${t}.`;
      const k = g.kind === "joint" ? "a jointly required premise" : g.kind === "alternative" ? "one of the alternative premises (any one is enough)" : "context for";
      return g.kind === "context" ? `${s} is context for ${t} (group ${g.label}); it is not needed.` : `${s} is ${k} of ${t} (group ${g.label}).`;
    }
    case "CONCLUDES":
      return `${s} concludes on ${t}.`;
    case "SUPPORTS":
      return `${s} is used as supporting ${t}.`;
    case "CONTRADICTS":
      return `${s} is used as contradicting ${t}.`;
    case "QUALIFIES":
      return `${s} is used as qualifying ${t}.`;
    case "PART_OF":
      return `${s} is an element of ${t}.`;
    case "RELATES_TO_ISSUE":
      return `${s} is linked to the element ${t}.`;
    case "IN_ARGUMENT":
      return `${s} is part of the argument ${t}.`;
    case "CITES":
      return `${s} is cited by ${t}${e.role ? ` as ${directionWord(e.role).toLowerCase()}` : ""}.`;
    case "RAISES":
      return `${s} raises the challenge ${t}.`;
    case "REBUTS":
      return `${s} disputes the conclusion ${t}.`;
    case "UNDERCUTS":
      return `${s} disputes that the step ${t} follows from its premises.`;
    case "CHALLENGES_PREMISE":
      return `${s} disputes the premise ${t}.`;
    case "GOVERNED_BY":
      return `${s} is cited for ${t}${e.role ? ` (${e.role})` : ""}.`;
    case "RELIEF_CLAIM":
      return `The relief ${t} is sought on the allegation ${s}.`;
    case "RELIEF_BASIS":
      return `${s} is a ${e.role === "legal" ? "legal" : "factual"} basis for the relief ${t}.`;
    case "RULING_ON":
      return `Someone linked the court's ruling ${s} to ${t}.`;
    default:
      return `${s} → ${t}.`;
  }
}

export function EdgeView({ ctx, edge }: { ctx: Ctx; edge: ProofEdge }) {
  const s = ctx.nodes.get(edge.source);
  const t = ctx.nodes.get(edge.target);
  const court = edge.kind === "RULING_ON" || edge.kind === "RELIEF_BASIS" || edge.kind === "RELIEF_CLAIM";
  return (
    <>
    <PanelSection title="Connection">
      <div className="an-pad">
        <p className="pfi-sentence">{edgeSentence(edge, nameOf(s, edge.source), nameOf(t, edge.target))}</p>
        <PropertyList labelWidth={92}>
          <Prop label="From">
            <button type="button" className="ref-link pfi-ref" onClick={() => ctx.onSelect(edge.source)}>
              {s ? `${KIND_WORD[s.kind]}: ${shorten(s.label, 80)}` : edge.source}
            </button>
          </Prop>
          <Prop label="To">
            <button type="button" className="ref-link pfi-ref" onClick={() => ctx.onSelect(edge.target)}>
              {t ? `${KIND_WORD[t.kind]}: ${shorten(t.label, 80)}` : edge.target}
            </button>
          </Prop>
          {edge.label && <Prop label="Label">{edge.label}</Prop>}
          {edge.group && <Prop label="Group">{`${edge.group.label} · ${edge.group.kind_label || groupKindLabel(edge.group.kind)}`}</Prop>}
          {edge.role && edge.kind !== "CITES" && <Prop label="Role">{edge.role.replace(/_/g, " ")}</Prop>}
          {edge.review_status && !court && <Prop label="Review">{REVIEW_TEXT[edge.review_status] ?? edge.review_status}</Prop>}
        </PropertyList>
        <p className="an-note">
          {edge.kind === "RULING_ON"
            ? "The ruling is the court's; this link is not. Reviewing the link does not make it part of what the court decided."
            : "A connection records what someone put forward. It is not a finding."}
        </p>
      </div>
    </PanelSection>
    {court && <CourtEdgeSection key={edge.id} ctx={ctx} edge={edge} />}
    </>
  );
}
