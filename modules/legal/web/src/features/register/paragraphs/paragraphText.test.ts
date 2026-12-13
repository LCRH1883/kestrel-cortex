import assert from "node:assert/strict";
import { test } from "node:test";
import type { RegisterParagraphRow } from "../types.ts";
import {
  codePoints,
  leadingNumber,
  numberingGaps,
  pageText,
  partRuns,
  placeSelection,
  printedDiffers,
  returnsToMain,
  sentenceBreaks,
} from "./paragraphText.ts";

function row(id: number, label: string, extra: Partial<RegisterParagraphRow> = {}): RegisterParagraphRow {
  return {
    id,
    part: "Part 1",
    kind: "paragraph",
    level: 0,
    label,
    label_pinned: false,
    source_label: label,
    order: id,
    text: "",
    corrected_text: "",
    page: 1,
    page_end: null,
    page_manual: false,
    page_verified: true,
    anchor_id: null,
    claims: [],
    responses: [],
    ...extra,
  };
}

test("offsets sent to the server count characters, not UTF-16 units", () => {
  assert.equal(codePoints("a😀b", 3), 2);
  assert.equal(codePoints("plain", 3), 3);
});

test("a jump in the printed numbering points at the paragraph that probably holds the missing ones", () => {
  const rows = [row(1, "1"), row(2, "10"), row(3, "11")];
  assert.deepEqual([...numberingGaps(rows)], [[1, [2, 9]]]);
  // After one split the new piece has no printed number; the gap moves on to it.
  const split = [row(1, "1"), row(4, "2", { source_label: "" }), row(2, "3", { source_label: "10" })];
  assert.deepEqual([...numberingGaps(split)], [[4, [3, 9]]]);
  assert.equal(leadingNumber("8A"), 8);
});

test("numbering returns to the main sequence after sub-paragraphs", () => {
  const rows = [row(1, "1"), row(2, "1(a)", { level: 1 }), row(3, "2"), row(4, "3")];
  assert.deepEqual(
    rows.map((_, i) => returnsToMain(rows, i)),
    [false, false, true, false],
  );
});

test("pages read as a range when a paragraph runs over a page break; parts group in runs", () => {
  assert.equal(pageText(row(1, "1", { page: 2, page_end: 3 })), "pp. 2–3");
  assert.equal(pageText(row(1, "1", { page: 2 })), "page 2");
  const runs = partRuns([row(1, "1"), row(2, "1", { part: "Part 2" }), row(3, "2", { part: "Part 2" })]);
  assert.deepEqual(
    runs.map((r) => [r.part, r.rows.length]),
    [
      ["Part 1", 1],
      ["Part 2", 2],
    ],
  );
});

test("lost list numbers: split where a line ends a sentence and the next starts one, not at wrapped lines", () => {
  const text = "The Plaintiff is a company under the laws of British\nColumbia.\nMs. Example is its director.\n(a) first;\nThe end.";
  const cuts = sentenceBreaks(text);
  assert.deepEqual(
    cuts.map((c) => text.slice(c, c + 8)),
    ["Ms. Exam", "(a) firs", "The end."],
  );
});

test("a sub-paragraph's printed (a) is the same label as 5(a); a printed 10 on ¶3 is not", () => {
  assert.equal(printedDiffers(row(1, "5(a)", { level: 1, source_label: "(a)" })), false);
  assert.equal(printedDiffers(row(2, "3", { source_label: "10" })), true);
  assert.equal(printedDiffers(row(3, "3", { source_label: "" })), false);
});

test("a selection inside a paragraph splits it in place; the whole paragraph changes nothing", () => {
  const p = (id: number, text: string, page = 1) => ({ id, text, page, page_end: page, kind: "paragraph" }) as unknown as RegisterParagraphRow;
  const rows = [p(4, "The Defendant was employed as sales manager."), p(5, "The Defendant had access to the Widgets online\nstore and its customer accounts.")];

  const tail = placeSelection(rows, "access to the Widgets online store and its customer accounts", 1);
  assert.equal(tail.kind, "split");
  assert.ok(tail.kind === "split" && tail.paragraph.id === 5 && tail.offsets.length === 1, "the trailing full stop is not split off");
  assert.equal(Array.from(rows[1].text).slice(tail.kind === "split" ? tail.offsets[0] : 0).join(""), "access to the Widgets online\nstore and its customer accounts.");

  const middle = placeSelection(rows, "the Widgets online store", 1);
  assert.ok(middle.kind === "split" && middle.offsets.length === 2 && middle.piece === 1);
  const head = placeSelection(rows, "The Defendant had access", 1);
  assert.ok(head.kind === "split" && head.offsets.length === 1 && head.piece === 0, "the selection keeps the paragraph's place");

  assert.equal(placeSelection(rows, "The Defendant had access to the Widgets online store and its customer accounts.", 1).kind, "same");
  assert.equal(placeSelection(rows, "Costs.", 1).kind, "new");
});
