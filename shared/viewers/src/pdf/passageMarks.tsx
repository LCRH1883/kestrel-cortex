import type { CSSProperties } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import type { EvidenceUse } from "./types";

/**
 * Every link on one passage (anchor), with the look it gets in a reader
 * Reader passage highlights.
 *
 * - linked: the passage is linked to the claim being read for (or no claim was
 *   chosen). It gets a tint, a solid underline and a direction glyph.
 * - other: linked only to other claims. It gets a dotted underline and a tick.
 */
export interface PassageGroup {
  anchorId: number;
  uses: EvidenceUse[];
  /** The use that sets the look: the current claim's, else the first. */
  lead: EvidenceUse;
  linked: boolean;
  /** One line per link, for tooltips. */
  title: string;
}

export function groupUses(uses: EvidenceUse[] | undefined, currentClaim?: string): PassageGroup[] {
  const byAnchor = new Map<number, EvidenceUse[]>();
  for (const u of uses ?? []) {
    const list = byAnchor.get(u.anchor_id) ?? [];
    list.push(u);
    byAnchor.set(u.anchor_id, list);
  }
  const out: PassageGroup[] = [];
  for (const [anchorId, list] of byAnchor) {
    const current = currentClaim ? list.find((u) => u.claim === currentClaim) : list[0];
    const lead = current ?? list[0];
    out.push({
      anchorId,
      uses: list,
      lead,
      linked: !!current,
      title: list.map((u) => `${u.target}: ${u.direction_label}`).join("\n"),
    });
  }
  return out;
}

/** Highlight modifiers for a group, e.g. ["supports", "linked"] or ["other"]. */
export function groupMods(g: PassageGroup): string[] {
  return g.linked ? [g.lead.direction, "linked"] : ["other"];
}

const GLYPH: Record<string, string> = { supports: "d-supports", contradicts: "d-contradicts", context: "d-context" };

/**
 * One margin marker for the passages that start on the same line (or block).
 * Current claim: its direction glyph. Other claims only: a plain tick.
 * More than one link: the count beside it.
 */
export function PassageMarker({
  groups,
  className,
  style,
}: {
  groups: PassageGroup[];
  className: string;
  style?: CSSProperties;
}) {
  const lead = groups.find((g) => g.linked);
  const n = groups.reduce((sum, g) => sum + g.uses.length, 0);
  const title = groups.map((g) => g.title).join("\n");
  return (
    <span
      className={`${className} ${className}--${lead ? "linked" : "other"}`}
      style={style}
      title={title}
      role="img"
      aria-label={`${n} ${n === 1 ? "link" : "links"}: ${title.replace(/\n/g, "; ")}`}
    >
      {lead ? <i className={`dot ${GLYPH[lead.lead.direction] ?? "d-context"}`} /> : <i className="mark-tick" />}
      {n > 1 && <b className="num">{n}</b>}
    </span>
  );
}

/** What the highlight styles mean, shown under the page or text. */
export function PassageLegend({
  className,
  claim,
  other,
  overlaps,
  comments,
  code,
}: {
  className: string;
  claim?: string;
  /** Proceeding code; when given, the claim is a link to it. */
  code?: string;
  /** Some passages are linked only to other claims. */
  other: boolean;
  /** Some passages carry more than one link. */
  overlaps: boolean;
  comments: boolean;
}) {
  return (
    <div className={`passage-legend ${className}`}>
      <span className="passage-legend__head">{claim ? (
          <>
            Linked to{" "}
            {code ? (
              <RefLink to={claimUrl(code, claim)} title={`Open ${claim}`}>
                <span className="id">{claim}</span>
              </RefLink>
            ) : (
              <span className="id">{claim}</span>
            )}
            :
          </>
        ) : (
          "Highlights:"
        )}</span>
      <span>
        <i className="dot d-supports" aria-hidden /> Supports
      </span>
      <span>
        <i className="dot d-contradicts" aria-hidden /> Contradicts
      </span>
      <span>
        <i className="dot d-context" aria-hidden /> Context
      </span>
      {other && (
        <span>
          <i className="passage-legend__line passage-legend__line--other" aria-hidden /> Other claims
        </span>
      )}
      <span>
        <i className="passage-legend__line passage-legend__line--focus" aria-hidden /> Opened passage
      </span>
      {comments && (
        <span>
          <i className="passage-legend__line passage-legend__line--comment" aria-hidden /> Comment
        </span>
      )}
      {overlaps && (
        <span>
          <b className="num passage-legend__count">2</b> Links on one passage
        </span>
      )}
    </div>
  );
}
