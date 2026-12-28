import type { PartyAnswers, PleadingAnswers, RegisterParagraphRow } from "../types";
import { partRuns } from "./paragraphText.ts";

type Row = RegisterParagraphRow;

/** The answers a paragraph can have, in words, with the colour of their chip. */
export const ANSWERS: { key: string; label: string; tone: "ok" | "warn" | "bad" | "neutral" }[] = [
  { key: "denies", label: "Denied", tone: "bad" },
  { key: "partly", label: "Admitted in part", tone: "warn" },
  { key: "admits", label: "Admitted", tone: "ok" },
  { key: "no_knowledge", label: "Outside knowledge", tone: "neutral" },
];
/** Answers to the relief sought: a tab only while there is one. */
const RELIEF: typeof ANSWERS = [
  { key: "consents", label: "Consented", tone: "ok" },
  { key: "opposes", label: "Opposed", tone: "bad" },
  { key: "no_position", label: "No position", tone: "neutral" },
];

type Response = Pick<Row["responses"][number], "stance" | "stance_label" | "counts_as">;

const stanceChip = (r: Pick<Response, "stance" | "stance_label">) =>
  [...ANSWERS, ...RELIEF].find((a) => a.key === r.stance)
    ?? { key: r.stance, label: r.stance_label, tone: "neutral" as const };

/** The chip for one recorded answer; an answer this list does not know keeps the server's own words. */
export function answerChip(response: Response) {
  if (response.counts_as === "to_check") return { key: "to_check", label: "To check", tone: "warn" as const };
  if (response.counts_as === "by_rule" || response.counts_as === "none") return { key: "none", label: "No answer", tone: "neutral" as const };
  return stanceChip(response);
}

/** What is recorded behind a chip that is not the party's own answer; "" when the chip says it all. */
export function answerNote(response: Response & { rule_reference: string }): string {
  const position = stanceChip(response).label;
  if (response.counts_as === "to_check") return `Recorded as: ${position}`;
  if (response.counts_as !== "by_rule") return "";
  return [`Treated as: ${position}`, response.rule_reference].filter(Boolean).join(", ");
}

/** Where the chosen party stands on a counted paragraph; "none" while no party has a recorded answer. */
const standing = (p: Row, party: number | null) =>
  p.standing.find((s) => s.party_id === party) ?? { state: "none" as const, stances: [] as string[] };

/**
 * Whether a paragraph is in a tab, for the chosen party. "" is all of them. The rest cover the paragraphs the count
 * covers, as the server counted them, except positions on relief, which are never part of the count.
 */
export function inTab(p: Row, tab: string, party: number | null): boolean {
  if (!tab) return true;
  if (RELIEF.some((a) => a.key === tab)) {
    return p.responses.some((r) => r.responding_party_id === party && r.counts_as === "relief" && r.stance === tab);
  }
  if (!p.counted) return false;
  const { state, stances } = standing(p, party);
  if (tab === "none") return state === "none" || state === "by_rule";
  return tab === "to_check" ? state === "to_check" : state === "answered" && stances.includes(tab);
}

/** The rows a tab shows: its paragraphs, each with the sub-paragraphs under it. */
export function tabRows(rows: Row[], tab: string, party: number | null): Set<number> {
  const shown = new Set<number>();
  let under: Row | null = null;
  for (const p of rows) {
    if (under && (p.part !== under.part || (p.kind === "paragraph" && p.level <= under.level))) under = null;
    if (inTab(p, tab, party)) {
      shown.add(p.id);
      if (p.kind === "paragraph" && !under) under = p;
    } else if (under && p.kind === "paragraph") {
      shown.add(p.id);
    }
  }
  return shown;
}

export function answerTabs(rows: Row[], party: number | null): { key: string; label: string; count: number }[] {
  const numbered = rows.filter((p) => p.kind === "paragraph");
  const tab = (key: string, label: string) => ({ key, label, count: numbered.filter((p) => inTab(p, key, party)).length });
  const used = (t: { count: number }) => t.count > 0;
  return [
    tab("", "All"),
    tab("none", "No answer"),
    ...[tab("to_check", "To check")].filter(used),
    ...ANSWERS.map((a) => tab(a.key, a.label)),
    ...RELIEF.map((a) => tab(a.key, a.label)).filter(used),
  ];
}

/** The words under the pleading's outline: how much one party answered, then what is left. */
export function answerWords(party: PartyAnswers, unit: string, total: number): { title: string; rest: string[] } {
  return {
    title: `${party.name} answered ${party.answered} of ${total} ${total === 1 ? unit.replace(/s$/, "") : unit}`,
    rest: [
      party.to_check && `${party.to_check} to check`,
      party.none && `${party.none} with no answer recorded`,
      party.by_rule && `${party.by_rule} with only a position set by a rule`,
    ].filter((x): x is string => !!x),
  };
}

/** One line for the Documents list: one party's count, or the party that has answered least when there are several. */
export function answersLine(a: PleadingAnswers | null): { text: string; answered: number; total: number; toCheck: number } | null {
  if (!a?.parties.length || !a.total) return null;
  const least = a.parties.reduce((x, y) => (y.answered < x.answered ? y : x));
  const count = `${least.answered} of ${a.total}`;
  return {
    text: a.parties.length === 1 ? `${count} ${a.total === 1 ? a.unit.replace(/s$/, "") : a.unit} answered`
      : `${a.parties.length} parties · fewest ${count}`,
    answered: least.answered, total: a.total, toCheck: a.parties.reduce((n, p) => n + p.to_check, 0),
  };
}

export interface OutlineEntry {
  /** The paragraph or heading to go to. */
  id: number;
  title: string;
  /** "¶ 1–34"; "" when it holds no numbered paragraph. */
  range: string;
  headings: { id: number; title: string; range: string; ids: number[] }[];
  ids: number[];
}

/** The numbers a run of paragraphs covers, from its main paragraphs: "¶ 5–12". */
function rangeOf(rows: Row[]): string {
  const main = rows.filter((p) => p.kind === "paragraph" && p.level === 0);
  if (!main.length) return "";
  const [first, last] = [main[0].label, main[main.length - 1].label];
  return first === last ? `¶ ${first}` : `¶ ${first}–${last}`;
}

/** What the pleading contains: its Parts, and the headings inside each, with the paragraphs they cover. */
export function pleadingOutline(paragraphs: Row[]): OutlineEntry[] {
  return partRuns(paragraphs).map(({ part, rows }) => {
    const starts = rows.flatMap((p, i) => (p.kind === "heading" ? [i] : []));
    return {
      id: rows[0].id,
      title: part || "No part",
      range: rangeOf(rows),
      ids: rows.map((p) => p.id),
      headings: starts.map((at, n) => {
        const under = rows.slice(at, starts[n + 1]);
        return { id: rows[at].id, title: rows[at].text, range: rangeOf(under), ids: under.map((p) => p.id) };
      }),
    };
  });
}
