// Plain-words formatting of the raw indicators (one meaning each; never combined).

import type { KeyEventMetrics, SourceCounts } from "../insights/types";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function coverageText(m: KeyEventMetrics) {
  const c = m.issue_coverage;
  const parts: string[] = [];
  if (c.direct_claims.length) parts.push(c.direct_claims.join(", "));
  if (c.direct_elements.length) parts.push(plural(c.direct_elements.length, "element"));
  const main = parts.join(" · ") || "None recorded";
  const indirect = c.indirect_claims.length ? `via incidents: ${c.indirect_claims.join(", ")}` : "";
  return { main, indirect, claimLevel: claimLevelText(m) };
}

/** Allegation-level links (a proposition linked to an allegation with no element), in words; "" when none. */
export function claimLevelText(m: KeyEventMetrics) {
  const level = m.issue_coverage.claim_level ?? [];
  return level.length ? `allegation-level, no element: ${level.map((x) => x.claim).join(", ")}` : "";
}

export function sourcesText(s: SourceCounts) {
  return {
    main: `${plural(s.occurrences, "occurrence")} · ${plural(s.origins, "origin")}`,
    sub: [
      plural(s.items, "item"),
      s.supporting_origins ? `${s.supporting_origins} supporting` : "",
      s.challenging_origins ? `${s.challenging_origins} challenging` : "",
      s.unreviewed_candidates ? `${plural(s.unreviewed_candidates, "possible common origin")} to review` : "",
    ]
      .filter(Boolean)
      .join(" · "),
  };
}

export function disputeText(m: KeyEventMetrics) {
  const d = m.dispute;
  const parts = [
    d.disputed ? "Disputed" : "",
    d.competing_accounts ? plural(d.competing_accounts, "competing account") : "",
    d.contrary_relations ? plural(d.contrary_relations, "contrary relation") : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "None recorded";
}

export function bridgesText(m: KeyEventMetrics) {
  return m.bridges_incidents.length >= 2 ? m.bridges_incidents.join(", ") : "";
}

export const betweennessText = (b: number) => b.toFixed(3);

/** What each indicator means, in one plain sentence (shown beside the value in Details). */
export const MEANING = {
  issue_coverage:
    "Allegations linked to this event directly, elements reached through propositions about it, and allegations reached only through its incidents. A proposition linked to an allegation without an element is listed apart as allegation-level, not counted as an element.",
  degree: "How many other events this one is joined to in the projection (each neighbour counted once).",
  betweenness:
    "Share of shortest routes between other events that pass through this one, from 0 to 1, in this projection only.",
  articulation: "Whether removing this event would split the projection into more parts. It does not mean an argument fails.",
  component: "The connected part of the projection this event sits in, and how many events that part has.",
  bridges: "Incidents of this event and its neighbours; two or more means it connects them in this projection.",
  sources: "Every cited copy counted, then distinct items, then distinct origins (identical bytes and reviewed origin groups count once). A review aid, not evidentiary weight.",
  dispute: "Whether the event is marked disputed, accounts that compete, and relations recorded as contrary or disputed.",
  cross_case: "Cases in the chosen comparison that may see this event.",
  gaps: "Workflow prompts such as an unknown date or no recorded source; not an adverse conclusion.",
} as const;
