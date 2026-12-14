// Types and calls mirroring the step 5 treatment check (server/research: TreatmentCheck, CitingCaseReview).
// A check sends only the authority's citation to A2AJ, and only when the user clicks "Check for citing cases".
// A2AJ lists citing cases but cannot say how they treated the authority: the user records that here.

import { api } from "@caseorg/api-client/api";

export type Treatment =
  | "followed"
  | "applied"
  | "considered"
  | "distinguished"
  | "doubted"
  | "not_followed"
  | "overruled"
  | "reversed_on_appeal"
  | "affirmed_on_appeal"
  | "irrelevant";

export type TreatmentFilter = "all" | "new" | "unreviewed" | "reviewed" | "appeal_hint";

/** The counts shown on authority payloads (`authority_summary.treatment`). */
export interface TreatmentSummary {
  checked_at: string | null;
  new_count: number;
  unreviewed_count: number;
  /** doubted, not followed, overruled, reversed on appeal. */
  negative_count: number;
}

export interface CitingReview {
  treatment: Treatment;
  note: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
}

export interface CitingRow {
  citation: string;
  year: number | null;
  court_code: string;
  court: string;
  jurisdiction: string;
  /** Built offline from the citation; "" when unknown. */
  canlii_url: string;
  /** In the latest check's new citations. */
  is_new: boolean;
  /** A higher court in the same chain (or the SCC) cites it: possibly an appeal of this decision. */
  higher_or_same_court_appeal_hint: boolean;
  review: CitingReview | null;
}

export interface TreatmentOut {
  authority_id: number;
  checked_at: string | null;
  checked_by: string | null;
  citing_total: number;
  incomplete: boolean;
  new_count: number;
  unreviewed_count: number;
  appeal_hint_count: number;
  counts_by_treatment: Partial<Record<Treatment, number>>;
  citing: CitingRow[];
  page: number;
  pages: number;
}

export interface TreatmentQuery {
  filter: TreatmentFilter;
  court: string;
  year_from: string;
  page: number;
}

export const PAGE_SIZE = 100;

/** Each treatment's word, a short definition, and its mark (shape + colour; always shown next to the word). */
export const TREATMENTS: { value: Treatment; label: string; help: string; dot: string; negative?: boolean }[] = [
  { value: "followed", label: "Followed", help: "Relied on it and reached the same result.", dot: "d-supports" },
  { value: "applied", label: "Applied", help: "Applied its principle to different facts.", dot: "d-supports" },
  { value: "affirmed_on_appeal", label: "Affirmed on appeal", help: "This decision was upheld on appeal.", dot: "ok" },
  { value: "considered", label: "Considered", help: "Discussed it without following or rejecting it.", dot: "d-context" },
  {
    value: "distinguished",
    label: "Distinguished",
    help: "Found it does not apply because the facts or issues differ.",
    dot: "d-partly",
  },
  { value: "doubted", label: "Doubted", help: "Questioned whether it was rightly decided.", dot: "warn", negative: true },
  {
    value: "not_followed",
    label: "Not followed",
    help: "Declined to follow it, usually a court of the same level.",
    dot: "d-adverse",
    negative: true,
  },
  {
    value: "overruled",
    label: "Overruled",
    help: "A higher court held it wrongly decided: no longer good law.",
    dot: "error",
    negative: true,
  },
  {
    value: "reversed_on_appeal",
    label: "Reversed on appeal",
    help: "This decision was overturned on appeal.",
    dot: "error",
    negative: true,
  },
  {
    value: "irrelevant",
    label: "Not relevant",
    help: "Cites it in passing, or for nothing that matters here.",
    dot: "d-no_knowledge",
  },
];

export function treatmentInfo(t: Treatment) {
  return TREATMENTS.find((x) => x.value === t) ?? { value: t, label: t, help: "", dot: "" };
}

const base = (code: string, id: number) => `proceedings/${code}/authorities/${id}`;

/** Asks A2AJ for the cases citing this authority (sends the citation only). */
export function runTreatmentCheck(code: string, authorityId: number) {
  return api<TreatmentOut>(`${base(code, authorityId)}/treatment-check`, { method: "POST" });
}

/** The latest stored check, filtered and paginated (no network beyond the app server). */
export function getTreatment(code: string, authorityId: number, q: TreatmentQuery) {
  const s = new URLSearchParams({ filter: q.filter, page: String(q.page), page_size: String(PAGE_SIZE) });
  if (q.court) s.set("court", q.court);
  if (q.year_from) s.set("year_from", q.year_from);
  return api<TreatmentOut>(`${base(code, authorityId)}/treatment?${s}`);
}

export function saveCitingReview(code: string, authorityId: number, body: { citation: string; treatment: Treatment; note: string }) {
  return api<CitingRow>(`${base(code, authorityId)}/treatment/reviews`, { method: "PUT", body: JSON.stringify(body) });
}

/** DELETE that tolerates the empty 204. */
export async function clearCitingReview(code: string, authorityId: number, citation: string) {
  try {
    await api<null>(`${base(code, authorityId)}/treatment/reviews?${new URLSearchParams({ citation })}`, { method: "DELETE" });
  } catch (e) {
    if (e instanceof SyntaxError) return;
    throw e;
  }
}
