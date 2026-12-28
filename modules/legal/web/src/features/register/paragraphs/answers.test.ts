import assert from "node:assert/strict";
import { test } from "node:test";
import type { RegisterParagraphRow } from "../types.ts";
import { answerChip, answerNote, answerTabs, answersLine, answerWords, inTab, pleadingOutline, tabRows } from "./answers.ts";

const ACME = 7;
const BETA = 8;
type Standing = RegisterParagraphRow["standing"];
const said = (party_id: number, ...stances: string[]): Standing => [{ party_id, state: "answered", stances }];
const stands = (party_id: number, state: Standing[number]["state"]): Standing => [{ party_id, state, stances: [] }];

const row = (id: number, label: string, standing: Standing = [], extra: Partial<RegisterParagraphRow> = {}) => ({
  id, part: "Part 1", kind: "paragraph", level: 0, label, text: `Text ${label}`, claims: [], responses: [],
  counted: true, standing, ...extra,
}) as unknown as RegisterParagraphRow;
const heading = (id: number, text: string) => row(id, "", [], { kind: "heading", text, counted: false });
const relief = [{ responding_party_id: ACME, stance: "opposes", stance_label: "Opposes", counts_as: "relief" }] as RegisterParagraphRow["responses"];

const PLEADING = [
  heading(1, "The parties"),
  row(2, "1", [...said(ACME, "admits"), ...said(BETA, "denies")]),
  row(3, "2", [...said(ACME, "denies"), ...stands(BETA, "none")]),
  heading(4, "The request"),
  row(5, "3", stands(ACME, "to_check")),
  row(6, "3(a)", [], { level: 1, counted: false }),
  row(7, "4", stands(ACME, "by_rule")),
  row(8, "5", [], { part: "Part 2", counted: false, responses: relief }),
];
const counts = (party: number | null, rows = PLEADING) => answerTabs(rows, party).map((t) => [t.label, t.count]);

test("tabs count what the chosen party answered, and show To check and relief only when there are some", () => {
  assert.deepEqual(counts(ACME), [
    ["All", 6], ["No answer", 1], ["To check", 1], ["Denied", 1], ["Admitted in part", 0], ["Admitted", 1],
    ["Outside knowledge", 0], ["Opposed", 1],
  ]);
  assert.deepEqual(counts(BETA), [
    ["All", 6], ["No answer", 3], ["Denied", 1], ["Admitted in part", 0], ["Admitted", 0], ["Outside knowledge", 0],
  ]);
});

test("with no answer recorded, every counted paragraph is under No answer", () => {
  assert.deepEqual(counts(null, [row(1, "1"), row(2, "1(a)", [], { level: 1, counted: false }), heading(3, "Next")])[1], ["No answer", 1]);
});

test("headings show under All only", () => {
  assert.ok(inTab(PLEADING[0], "", ACME));
  assert.ok(!inTab(PLEADING[0], "none", ACME));
});

test("a tab shows the sub-paragraphs under its paragraphs, and not the ones after them", () => {
  assert.deepEqual([...tabRows(PLEADING, "to_check", ACME)], [5, 6]);
  assert.deepEqual([...tabRows(PLEADING, "denies", ACME)], [3]);
  assert.equal(tabRows(PLEADING, "", ACME).size, PLEADING.length);
});

test("only the party's own words show as its answer", () => {
  const response = (counts_as: string) => ({ stance: "admits", stance_label: "Admits", rule_reference: "Rule 3-3(8)", counts_as }) as
    Parameters<typeof answerNote>[0];
  const shown = (counts_as: string) => [answerChip(response(counts_as)).label, answerNote(response(counts_as))];
  assert.deepEqual(shown("answered"), ["Admitted", ""]);
  assert.deepEqual(shown("to_check"), ["To check", "Recorded as: Admitted"]);
  assert.deepEqual(shown("by_rule"), ["No answer", "Treated as: Admitted, Rule 3-3(8)"]);
  assert.deepEqual(shown("none"), ["No answer", ""]);
});

test("the count names the party and what is left", () => {
  const party = { party_id: ACME, name: "Acme", answered: 28, to_check: 2, by_rule: 1, none: 3, by_stance: {} };
  assert.deepEqual(answerWords(party, "facts", 34), {
    title: "Acme answered 28 of 34 facts",
    rest: ["2 to check", "3 with no answer recorded", "1 with only a position set by a rule"],
  });
  assert.equal(answerWords({ ...party, answered: 1 }, "facts", 1).title, "Acme answered 1 of 1 fact");
});

test("an answer the list does not know keeps its own words", () => {
  assert.equal(answerChip({ stance: "deemed", stance_label: "Deemed denied", counts_as: "answered" }).label, "Deemed denied");
});

test("the outline lists Parts and their headings with the paragraphs each covers", () => {
  const outline = pleadingOutline(PLEADING);
  assert.deepEqual(outline.map((p) => [p.title, p.range]), [["Part 1", "¶ 1–4"], ["Part 2", "¶ 5"]]);
  assert.deepEqual(outline[0].headings.map((h) => [h.title, h.range, h.ids]), [
    ["The parties", "¶ 1–2", [1, 2, 3]], ["The request", "¶ 3–4", [4, 5, 6, 7]],
  ]);
});

test("the Documents list gives one party's count, or the smallest of several", () => {
  const party = (party_id: number, answered: number, to_check = 0) =>
    ({ party_id, name: `P${party_id}`, answered, to_check, by_rule: 0, none: 0, by_stance: {} });
  const line = (...parties: ReturnType<typeof party>[]) => answersLine({ unit: "facts", total: 34, parties });
  assert.deepEqual(line(party(1, 28, 2)), { text: "28 of 34 facts answered", answered: 28, total: 34, toCheck: 2 });
  assert.equal(line(party(1, 28), party(2, 20, 1), party(3, 30, 3))!.text, "3 parties · fewest 20 of 34");
  assert.equal(line(party(1, 28), party(2, 20, 1), party(3, 30, 3))!.toCheck, 4);
  assert.equal(line(), null);
  assert.equal(answersLine(null), null);
});
