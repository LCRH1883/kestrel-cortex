import { Popover } from "antd";
import { TextAction } from "../../claims/ui";

/** Every box and line of the map in words: "How to read this map". */
export function ProofReading() {
  return (
    <div className="pf-reading">
      <p>
        The map shows what must be established, what is relied on for it, the reasoning steps that connect them, and how each step
        is challenged. It records reasoning; it does not decide anything.
      </p>
      <dl className="pfi-legend">
        <dt>Source boxes</dt>
        <dd>An evidence use or passage. “Supports”, “contradicts” or “qualifies” is written on its line.</dd>
        <dt>Proposition</dt>
        <dd>One factual assertion, with who asserts it.</dd>
        <dt>Reasoning step (I1, I2 …)</dt>
        <dd>A move from premises to one conclusion, put forward by a party or as your working step.</dd>
        <dt>Premise groups</dt>
        <dd>
          “Jointly required” — every premise in the group is needed. “Any one of” — one is enough. “Context” — background only.
          Every group that is not context is needed. The number of lines into a step is not a measure of anything.
        </dd>
        <dt>Element and allegation</dt>
        <dd>What must be established, and the claim it belongs to.</dd>
        <dt>Challenge</dt>
        <dd>Someone disputes a premise, the step itself, or its conclusion. Steps that rely on it are flagged for review.</dd>
        <dt>Authority pinpoint</dt>
        <dd>A paragraph of law linked to reasoning, with its role (supporting, adverse, limiting, distinguishing).</dd>
        <dt>Relief sought (R1, R2 …)</dt>
        <dd>A result a party asks for, with its claims, legal basis and factual basis.</dd>
        <dt>Made by the court</dt>
        <dd>A finding or ruling in the court's own words, with its document, page or paragraph, and scope. It has no review state.</dd>
        <dt>Review state</dt>
        <dd>Written on each box: proposed, reviewed or rejected. Review means you checked it, not that it is proved. A reviewed link to a ruling is still only a link.</dd>
        <dt>Working on the map</dt>
        <dd>Drag a box to pin it. Drag from the handle on a box's edge to another box to propose a step, a premise or a challenge; a form opens on the right.</dd>
      </dl>
    </div>
  );
}

/** The four kinds of line. Each line on the map also has its word; "How to read this map" explains every box. */
export function ProofLegend({ fallback }: { fallback: boolean }) {
  return (
    <div className="pf-key" role="note" aria-label="Kinds of line">
      {[["source", "Source"], ["needed", "Needed"], ["concludes", "Concludes"], ["challenges", "Challenges"]].map(([k, word]) => (
        <span key={k}><i className={`pf-key-${k}`} aria-hidden />{word}</span>
      ))}
      <Popover trigger="click" placement="topLeft" title="How to read this map" content={<ProofReading />}>
        <TextAction className="cl-link pf-how">How to read this map</TextAction>
      </Popover>
      {fallback && <span>Simple layout in use</span>}
    </div>
  );
}
