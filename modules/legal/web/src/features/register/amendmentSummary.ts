// The version comparison put in plain words: what each row is, and what applying it will do.
import { linkChoices, needsLook, SAME_WORDING, type EditableMapping } from "./amendmentRows.ts";
import type { ParagraphMappingKind } from "./types.ts";

/** What a row is called in the list of changes. */
export const KIND_WORDS: Record<ParagraphMappingKind, string> = {
  unchanged: "Same",
  renumbered: "Renumbered",
  changed: "Reworded",
  added: "New",
  removed: "Removed",
  split: "Split",
  merged: "Joined",
  uncertain: "Not sure",
};

export const kindWord = (row: EditableMapping) => (row.kind === "removed" && row.struck_in_pdf ? "Struck out" : KIND_WORDS[row.kind]);

const para = (n: string) => `¶${n}`;

/** "¶3", "was ¶4" or "was ¶3, now ¶4". */
export function whereText(row: EditableMapping): string {
  const was = row.old_paragraph?.paragraph_number;
  const now = row.new_paragraph?.paragraph_number;
  if (was && now) return was === now ? para(now) : `was ${para(was)}, now ${para(now)}`;
  return now ? para(now) : was ? `was ${para(was)}` : "";
}

/** "A", "A and B", "A, B and C". */
export function listed(names: string[]): string {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

const upperFirst = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Rows the app cannot settle by itself come first; rows with the same wording are folded away. */
export function grouped(rows: EditableMapping[], ask: ReadonlySet<string>) {
  return {
    ask: rows.filter((r) => ask.has(r.key)),
    changed: rows.filter((r) => !ask.has(r.key) && !SAME_WORDING.includes(r.kind)),
    same: rows.filter((r) => !ask.has(r.key) && SAME_WORDING.includes(r.kind)),
  };
}

/**
 * Rows to put under "Needs your decision" when the comparison opens: ones the app could not place, removed
 * paragraphs whose wording may still be pleaded, and reworded ones whose claims or answers are not proposed
 * to move (the PDF did not show it is the same paragraph), so they would be left behind unnoticed.
 */
export const asksUser = (r: EditableMapping) =>
  r.kind === "uncertain" ||
  needsLook(r) ||
  (!!r.picked && r.picked.claims.length + r.picked.facts.length + r.picked.responses.length === 0);

/** Claims that a paragraph of the new version pleads once the rows are applied. */
export function pleadedAfter(rows: EditableMapping[]): Set<number> {
  const out = new Set<number>();
  for (const r of rows) {
    if (!r.new_paragraph_id) continue;
    for (const c of r.new_paragraph?.claim_links ?? []) out.add(c.claim_id);
    if (r.picked) r.picked.claims.forEach((id) => out.add(id));
    else if (r.carry_links) for (const c of r.old_paragraph?.claim_links ?? []) out.add(c.claim_id);
  }
  return out;
}

/** One sentence: what applying this row does to the allegations, facts and answers on the paragraph. */
export function whatHappens(row: EditableMapping, pleaded: ReadonlySet<number> = new Set()): string {
  if (row.kind === "added") return "Nothing to carry over.";
  const c = linkChoices(row.old_paragraph);
  const total = c.claims.length + c.facts.length + c.responses.length;
  if (!total) return "Nothing is linked to it.";

  if (row.kind === "removed") {
    const ending = (row.old_paragraph?.claim_links ?? []).filter((l) => !pleaded.has(l.claim_id));
    const names = c.claims.filter((x) => ending.some((l) => l.claim_id === x.id)).map((x) => x.name);
    if (!c.claims.length) return "Its facts and answers stay with the earlier version.";
    if (!names.length) return `${listed(c.claims.map((x) => x.name))} stay${c.claims.length === 1 ? "s" : ""} as ${c.claims.length === 1 ? "it is" : "they are"}: another paragraph still pleads ${c.claims.length === 1 ? "it" : "them"}.`;
    const one = names.length === 1;
    const who = `${one ? "Claim" : "Claims"} ${listed(names)}`;
    if (row.removed_disposition === "strike_orphaned_claims") {
      return `${who} will be marked Struck out. ${one ? "It stays" : "They stay"} in your list so you can still refer to ${one ? "it" : "them"}.`;
    }
    if (row.removed_disposition === "withdraw_orphaned_claims") return `${who} will be marked Withdrawn.`;
    if (row.removed_disposition === "retain_historical") return `${who} ${one ? "stays" : "stay"} linked to the earlier version only.`;
    return `${who} ${one ? "stays" : "stay"} open, with a check added so you can decide later.`;
  }

  const to = row.new_paragraph ? para(row.new_paragraph.paragraph_number) : "the new version";
  if (!row.picked) {
    return row.carry_links ? `Its claims and answers carry over to ${to}.` : "Its claims and answers stay with the earlier version.";
  }
  const names = (moving: boolean) => [
    ...c.claims.filter((x) => row.picked!.claims.includes(x.id) === moving).map((x) => `claim ${x.name}`),
    ...c.facts.filter((x) => row.picked!.facts.includes(x.id) === moving).map((x) => `fact ${x.name}`),
    ...c.responses.filter((x) => row.picked!.responses.includes(x.id) === moving).map((x) => `the answer “${x.name}”`),
  ];
  const moving = names(true);
  const staying = names(false);
  const stays = staying.length ? ` ${upperFirst(listed(staying))} ${staying.length === 1 ? "stays" : "stay"} with the earlier version.` : "";
  if (!moving.length) return `Nothing moves to ${to}.${stays}`;
  return `${upperFirst(listed(moving))} ${moving.length === 1 ? "moves" : "move"} to ${to}.${stays}`;
}

/** The removed-paragraph choices, in the user's words. */
export const REMOVED_CHOICES = [
  { value: "strike_orphaned_claims", label: "Mark its claims struck out", hint: "They stay in your list and can still be opened and cited." },
  { value: "withdraw_orphaned_claims", label: "Mark its claims withdrawn", hint: "" },
  { value: "retain_historical", label: "Leave its claims as they are, linked to the earlier version only", hint: "" },
  { value: "review", label: "Decide later", hint: "The claims stay open and a check is added to Document checks." },
] as const;
