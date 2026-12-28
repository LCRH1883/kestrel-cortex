import type {
  CompareParagraphSummary,
  ConfirmParagraphMappingInput,
  ParagraphMappingItem,
  ParagraphMappingKind,
  RemovedAllegationDisposition,
} from "./types";

/** One row of the version comparison while it is being edited. */
export interface EditableMapping {
  key: string;
  id?: number;
  old_paragraph_id: number | null;
  new_paragraph_id: number | null;
  old_paragraph: CompareParagraphSummary | null;
  new_paragraph: CompareParagraphSummary | null;
  kind: ParagraphMappingKind;
  carry_links: boolean;
  /** Set only when links are ticked one by one (the wording changed). */
  picked?: PickedLinks;
  merged_from?: string[];
  similar: Array<{ id: number; label: string; text: string }>;
  similar_checked: boolean;
  removed_disposition?: RemovedAllegationDisposition;
  /** The new version's PDF still prints this removed paragraph, struck out. */
  struck_in_pdf?: boolean;
  summary: string;
}

export interface PickedLinks {
  claims: number[];
  facts: number[];
  responses: number[];
}

export type LinkKind = keyof PickedLinks;

export interface LinkChoice {
  id: number;
  name: string;
  hint: string;
}

const NONE: PickedLinks = { claims: [], facts: [], responses: [] };
export const SAME_WORDING: ParagraphMappingKind[] = ["unchanged", "renumbered"];

export const paragraphName = (p: CompareParagraphSummary) => `${p.part ? `${p.part} ` : ""}¶ ${p.paragraph_number}`;

/** Every allegation, fact and response on a paragraph, as ticks. */
export function linkChoices(p: CompareParagraphSummary | null): Record<LinkKind, LinkChoice[]> {
  return {
    claims: (p?.claim_links ?? []).map((c) => ({
      id: c.claim_id,
      name: c.local_id || c.claim_local_id || `Claim #${c.claim_id}`,
      hint: c.title ?? "",
    })),
    facts: (p?.facts ?? []).map((f) => ({ id: f.id, name: f.local_id, hint: f.title })),
    responses: (p?.responses ?? []).map((r) => ({ id: r.id, name: `${r.title}: ${r.stance_label}`, hint: "" })),
  };
}

const all = (p: CompareParagraphSummary | null): PickedLinks => {
  const c = linkChoices(p);
  return { claims: c.claims.map((x) => x.id), facts: c.facts.map((x) => x.id), responses: c.responses.map((x) => x.id) };
};

const count = (l: PickedLinks) => l.claims.length + l.facts.length + l.responses.length;

/** Links are ticked one by one when the wording changed and there is something to tick. */
function picksLinks(kind: ParagraphMappingKind, oldP: CompareParagraphSummary | null, newId: number | null) {
  return !SAME_WORDING.includes(kind) && kind !== "removed" && kind !== "added" && !!newId && count(all(oldP)) > 0;
}

/** What a confirmed row already has on its new paragraph, so reopening shows the real state. */
function alreadyThere(oldP: CompareParagraphSummary | null, newP: CompareParagraphSummary | null): PickedLinks {
  const claims = new Set((newP?.claim_links ?? []).map((c) => c.claim_id));
  const facts = new Set((newP?.facts ?? []).map((f) => f.id));
  const parties = new Set((newP?.responses ?? []).map((r) => r.party_id));
  return {
    claims: (oldP?.claim_links ?? []).map((c) => c.claim_id).filter((id) => claims.has(id)),
    facts: (oldP?.facts ?? []).map((f) => f.id).filter((id) => facts.has(id)),
    responses: (oldP?.responses ?? []).filter((r) => parties.has(r.party_id)).map((r) => r.id),
  };
}

/** Choices that end the removed paragraph's allegations: withdrawn, or struck out by the amendment. */
export const endsClaims = (d: RemovedAllegationDisposition | undefined) =>
  d === "withdraw_orphaned_claims" || d === "strike_orphaned_claims";

/** A paragraph the new PDF prints struck out is proposed as struck out; the user confirms or changes it. */
function proposedDisposition(m: ParagraphMappingItem): RemovedAllegationDisposition {
  const stored = m.removed_disposition ?? "review";
  const hasClaims = (m.old_paragraph?.claim_links ?? []).length > 0;
  return m.status !== "confirmed" && stored === "review" && m.struck_in_pdf && hasClaims ? "strike_orphaned_claims" : stored;
}

export function toEditable(items: ParagraphMappingItem[]): EditableMapping[] {
  return items.map((m, idx) => ({
    key: m.id ? `m-${m.id}` : `row-${idx}-${m.old_paragraph_id ?? "n"}-${m.new_paragraph_id ?? "n"}`,
    id: m.id,
    old_paragraph_id: m.old_paragraph_id,
    new_paragraph_id: m.new_paragraph_id,
    old_paragraph: m.old_paragraph,
    new_paragraph: m.new_paragraph,
    kind: m.kind,
    carry_links: m.carry_links ?? SAME_WORDING.includes(m.kind),
    picked: !picksLinks(m.kind, m.old_paragraph, m.new_paragraph_id)
      ? undefined
      : m.status === "confirmed"
        ? alreadyThere(m.old_paragraph, m.new_paragraph)
        : m.carry_links
          ? all(m.old_paragraph) // the PDF shows it is the same paragraph, amended: its links are proposed
          : NONE,
    merged_from: m.merged_from,
    similar: m.similar_new ?? [],
    similar_checked: m.status === "confirmed" && endsClaims(m.removed_disposition),
    removed_disposition: m.kind === "removed" ? proposedDisposition(m) : undefined,
    struck_in_pdf: m.struck_in_pdf ?? false,
    summary: m.summary ?? "",
  }));
}

export function withKind(row: EditableMapping, kind: ParagraphMappingKind): EditableMapping {
  const newP = row.new_paragraph;
  return {
    ...row,
    kind,
    carry_links: SAME_WORDING.includes(kind),
    picked: picksLinks(kind, row.old_paragraph, row.new_paragraph_id) ? (row.picked ?? NONE) : undefined,
    removed_disposition: kind === "removed" ? (row.removed_disposition ?? "review") : undefined,
    // Marking a matched paragraph as removed: the paragraph it was matched to is the one to look at.
    similar: row.similar.length || !newP ? row.similar : [{ id: newP.id, label: paragraphName(newP), text: newP.text }],
    similar_checked: false,
  };
}

export function withTick(row: EditableMapping, kind: LinkKind, id: number, on: boolean): EditableMapping {
  const picked = row.picked ?? NONE;
  const rest = picked[kind].filter((x) => x !== id);
  return { ...row, picked: { ...picked, [kind]: on ? [...rest, id] : rest } };
}

/** Move everything, or nothing. */
export function withAll(row: EditableMapping, on: boolean): EditableMapping {
  if (!row.picked) return { ...row, carry_links: on };
  return { ...row, picked: on ? all(row.old_paragraph) : NONE };
}

export const movesAnything = (row: EditableMapping) => (row.picked ? count(row.picked) > 0 : row.carry_links);

/** {earlier paragraph id: names of links that no row moves}. Split rows share one earlier paragraph. */
export function notMoved(rows: EditableMapping[]): Map<number, string[]> {
  const ticked = new Map<number, PickedLinks>();
  for (const r of rows) {
    if (!r.old_paragraph_id || !r.picked) continue;
    const t = ticked.get(r.old_paragraph_id) ?? NONE;
    ticked.set(r.old_paragraph_id, {
      claims: [...t.claims, ...r.picked.claims],
      facts: [...t.facts, ...r.picked.facts],
      responses: [...t.responses, ...r.picked.responses],
    });
  }
  const out = new Map<number, string[]>();
  for (const r of rows) {
    const t = r.old_paragraph_id ? ticked.get(r.old_paragraph_id) : undefined;
    if (!t || out.has(r.old_paragraph_id!)) continue;
    const c = linkChoices(r.old_paragraph);
    out.set(
      r.old_paragraph_id!,
      (["claims", "facts", "responses"] as const).flatMap((k) => c[k].filter((x) => !t[k].includes(x.id)).map((x) => x.name)),
    );
  }
  return out;
}

/** New paragraphs where one party's ticked answers disagree (it answered the joined paragraphs differently). */
export function clashingAnswers(rows: EditableMapping[]): Set<number> {
  const stances = new Map<string, Set<string>>();
  for (const r of rows) {
    for (const a of r.old_paragraph?.responses ?? []) {
      if (!r.new_paragraph_id || !r.picked?.responses.includes(a.id)) continue;
      const key = `${r.new_paragraph_id}:${a.party_id}`;
      stances.set(key, (stances.get(key) ?? new Set()).add(a.stance));
    }
  }
  return new Set([...stances].filter(([, s]) => s.size > 1).map(([key]) => Number(key.split(":")[0])));
}

/** Withdrawing claims needs a look at the new paragraphs that still say much the same. */
export const needsLook = (r: EditableMapping) =>
  r.kind === "removed" &&
  endsClaims(r.removed_disposition) &&
  r.similar.length > 0 &&
  (r.old_paragraph?.claim_links ?? []).length > 0 &&
  !r.similar_checked;

export function toInput(r: EditableMapping): ConfirmParagraphMappingInput {
  return {
    id: r.id,
    old_paragraph_id: r.old_paragraph_id,
    new_paragraph_id: r.new_paragraph_id,
    kind: r.kind,
    carry_links: movesAnything(r),
    ...(r.picked
      ? { carry_claim_ids: r.picked.claims, carry_fact_ids: r.picked.facts, carry_response_ids: r.picked.responses }
      : {}),
    ...(r.kind === "removed" && r.removed_disposition
      ? { removed_disposition: r.removed_disposition, similar_checked: r.similar_checked }
      : {}),
    summary: r.summary.trim(),
  };
}
