import { api } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";
import type { CitationRole, Confidence, Finding, FindingCitation } from "./reportData";

export const hypothesisStatuses = { open: "Open", favoured: "Favoured", inconclusive: "Inconclusive", rejected: "Rejected" };
export const assessmentRoles = { supports: "Supports", contradicts: "Contradicts", qualifies: "Qualifies" };

export interface Hypothesis {
  id: number;
  title: string;
  status: keyof typeof hypothesisStatuses;
  confidence: Confidence;
  rationale: string;
  gaps: string;
  revision: number;
  created_at: string;
  updated_at: string;
  counts: Record<CitationRole, number>;
  changed: boolean;
}

export interface FindingOption extends Finding { token: string }
export interface Assessment {
  finding_id: number;
  finding: FindingOption;
  role: CitationRole;
  note: string;
  changed: boolean;
  previous_sources: Pick<FindingCitation, "anchor_id" | "original_id" | "filename" | "locator">[];
}
export interface HypothesisDetail extends Hypothesis { links: Assessment[] }

export const hypothesesKey = (id: number) => ["investigations", id, "hypotheses"] as const;
export const hypothesesPath = (id: number) => `investigations/${id}/hypotheses`;
export const hypothesisUrl = (id: number, hypothesisId?: number, compare?: number) =>
  `${investigationUrl(id)}?view=hypotheses` + (hypothesisId ? `&hypothesis=${hypothesisId}` : "") +
  (hypothesisId && compare ? `&compare=${compare}` : "");
export const newHypothesisUrl = (id: number, findingId?: number) =>
  `${hypothesisUrl(id)}&new=1` + (findingId ? `&finding=${findingId}` : "");

export function loadHypothesis(id: number, hypothesisId: number, signal: AbortSignal) {
  return api<HypothesisDetail>(`${hypothesesPath(id)}/${hypothesisId}`, { signal });
}
