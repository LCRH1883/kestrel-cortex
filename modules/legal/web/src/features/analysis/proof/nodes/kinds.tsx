import { memo } from "react";
import { ProofNodeBox, type ProofNodeProps } from "./ProofNodeBox";

// One component per ProofNodeKind (source, proposition, inference step, legal issue, argument, counterargument,
// authority). Relief and court rulings are in ./court.tsx. Each draws a distinct outline (proof.css) and says what it is in words; nothing relies on
// colour.

/** Evidence use or bare source passage: a passage box with the label and page. */
export const SourceNode = memo(function SourceNode({ data, selected }: ProofNodeProps) {
  const n = data.node;
  return (
    <ProofNodeBox
      data={data}
      selected={selected}
      shape="source"
      meta={
        n.sublabel || n.source ? (
          <div className="pf-meta">
            {n.sublabel ?? `${n.source?.label}${n.source?.page ? ` p. ${n.source.page}` : ""}`}
          </div>
        ) : null
      }
    />
  );
});

/** Factual proposition with its local id. */
export const PropNode = memo(function PropNode({ data, selected }: ProofNodeProps) {
  return <ProofNodeBox data={data} selected={selected} shape="prop" />;
});

/** Reasoning step: its own shape (double outline, cut corners), local id, proponent and review state in words. */
export const InferenceNode = memo(function InferenceNode({ data, selected }: ProofNodeProps) {
  const { node, facts } = data;
  const parts = [facts.proponent ? `Advanced by ${facts.proponent}` : "Working step (no party)", facts.review].filter(Boolean);
  return (
    <ProofNodeBox
      data={data}
      selected={selected}
      shape={data.collapsed ? "inference pf-collapsed" : "inference"}
      meta={
        <div className="pf-meta">
          {data.collapsed ? (
            <>
              Collapsed: its premises are past the chain depth
              {data.onExpand && (
                <>
                  {" · "}
                  <button
                    type="button"
                    className="pf-expand nodrag"
                    onClick={(e) => {
                      e.stopPropagation();
                      data.onExpand?.();
                    }}
                  >
                    Expand
                  </button>
                </>
              )}
            </>
          ) : (
            parts.join(" · ") || node.sublabel
          )}
        </div>
      }
    />
  );
});

/** Legal element or issue. A proposed one (e.g. from a claim template) has a dashed outline and says "Proposed". */
export const ElementNode = memo(function ElementNode({ data, selected }: ProofNodeProps) {
  const { node } = data;
  if (node.review_status !== "proposed") return <ProofNodeBox data={data} selected={selected} shape="element" />;
  return (
    <ProofNodeBox data={data} selected={selected} shape="element pf-proposed"
      meta={<div className="pf-meta">{[node.sublabel, "Proposed, not yet reviewed"].filter(Boolean).join(" · ")}</div>} />
  );
});

/** Allegation / cause of action. */
export const ClaimNode = memo(function ClaimNode({ data, selected }: ProofNodeProps) {
  return <ProofNodeBox data={data} selected={selected} shape="claim" />;
});

/** Argument: the side in words ("Our side" / "Opposing"); opposing arguments get a dashed outline as well. */
export const ArgumentNode = memo(function ArgumentNode({ data, selected }: ProofNodeProps) {
  const side = data.node.side === "opposing" ? "argument-opp" : "argument";
  return (
    <ProofNodeBox
      data={data}
      selected={selected}
      shape={side}
      meta={
        data.facts.proponent || data.node.sublabel ? (
          <div className="pf-meta">{data.facts.proponent ? `Advanced by ${data.facts.proponent}` : data.node.sublabel}</div>
        ) : null
      }
    />
  );
});

/** Challenge: its kind in words (contrary premise, competing cause, credibility, rebuttal, undercutting). */
export const ChallengeNode = memo(function ChallengeNode({ data, selected }: ProofNodeProps) {
  const { facts, node } = data;
  const parts = [facts.proponent ? `Raised by ${facts.proponent}` : null, facts.review].filter(Boolean);
  return (
    <ProofNodeBox
      data={data}
      selected={selected}
      shape="challenge"
      meta={parts.length || node.sublabel ? <div className="pf-meta">{parts.join(" · ") || node.sublabel}</div> : null}
    />
  );
});

/** Authority pinpoint with its role (supporting, adverse, limiting, distinguishing). */
export const PinNode = memo(function PinNode({ data, selected }: ProofNodeProps) {
  return <ProofNodeBox data={data} selected={selected} shape="pin" />;
});
