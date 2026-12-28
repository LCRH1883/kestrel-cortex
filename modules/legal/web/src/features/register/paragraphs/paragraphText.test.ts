import assert from "node:assert/strict";
import { test } from "node:test";
import type { RegisterParagraphRow } from "../types.ts";
import {
  allegationWords,
  visibleWords,
  amendedWord,
  codePoints,
  leadingNumber,
  markedPieces,
  numberingGaps,
  pageText,
  paragraphView,
  partRuns,
  placeSelection,
  printedDiffers,
  struckTail,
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
    counted: true,
    standing: [],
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

test("markedPieces cuts the text where struck-out and underlined runs start and end", () => {
  const text = "The transfer was opposed brought.";
  const pieces = markedPieces(text, { struck: [[17, 24]], underlined: [[25, 32]] });
  assert.deepEqual(pieces.map((p) => [p.text, p.struck, p.underlined]), [
    ["The transfer was ", false, false],
    ["opposed", true, false],
    [" ", false, false],
    ["brought", false, true],
    [".", false, false],
  ]);
  assert.deepEqual(markedPieces(text, null), [{ text, struck: false, underlined: false }]);
});

{
  const text = "The application was opposed brought by the Defendant.\n4. The Defendant gave no notice\nat all.";
  const at = (s: string) => [text.indexOf(s), text.indexOf(s) + s.length] as [number, number];
  const marks = { struck: [at("opposed"), at("4. The Defendant gave no notice"), at("at all.")], underlined: [at("brought")] };

  test("a paragraph struck out whole comes off the end of the one before", () => {
    const tail = struckTail(text, marks);
    assert.deepEqual(tail.removed, [{ label: "4", text: "The Defendant gave no notice at all.", range: [text.indexOf("4."), text.length] }]);
    assert.equal(text.slice(0, tail.end), "The application was opposed brought by the Defendant.");
    assert.deepEqual(struckTail("Plain words.\nMore words.", { struck: [[13, 24]], underlined: [] }).removed, []);
  });

  test("an amended paragraph reads as it now stands, and as it stood before", () => {
    const words = (view: "shown" | "now" | "before") => paragraphView(text, marks, view).pieces.map((p) => p.text).join("");
    assert.equal(words("shown"), "The application was opposed brought by the Defendant.");
    assert.equal(words("now"), "The application was brought by the Defendant.");
    assert.equal(words("before"), "The application was opposed by the Defendant.");
    const now = paragraphView(text, marks, "now");
    assert.equal(text[now.at["The application was ".length]], "b"); // drawn offsets map back into the text
    assert.equal(now.at[now.at.length - 1], text.indexOf("\n"));
  });

  test("a wrapped change keeps the words on either side separate, including Korean text", () => {
    const text = "을병\n미납.";
    const view = paragraphView(text, { struck: [[1, 5]], underlined: [] }, "now");
    assert.equal(view.pieces.map((piece) => piece.text).join(""), "을\n.");
    assert.deepEqual(view.at, [0, 2, 5, 6]);
  });

  test("amendedWord names what the amendment did to a paragraph", () => {
    assert.equal(amendedWord({ text, marks }), "Reworded");
    assert.equal(amendedWord({ text: "A new one.", marks: { struck: [], underlined: [[0, 10]], label_added: true } }), "New");
    assert.equal(amendedWord({ text: "Same words.", marks: { struck: [], underlined: [], old_label: "6" } }), "Renumbered");
    assert.equal(amendedWord({ text: "Same words.", marks: null }), "");
    assert.equal(paragraphView("A new one.", { struck: [], underlined: [[0, 10]] }, "before").empty, true);
  });
}

test("allegation titles come from current wording even when the PDF shows removed text", () => {
  const marked = row(1, "1", { text: "The old new amount.\n2. Withdrawn.", marks: { struck: [[4, 7], [20, 33]], underlined: [] } });
  assert.equal(allegationWords(marked), "The new amount.");
  assert.equal(allegationWords({ ...marked, corrected_text: "A correction." }), "A correction.");
  assert.equal(allegationWords({ ...marked, left_out: true }), "");
});

test("Copy and Use as preserve the selected reading and code point offsets", () => {
  const p = row(1, "1", { text: "😀 The old new item.", marks: { struck: [[6, 9]], underlined: [[10, 13]] } });
  assert.equal(visibleWords(p, "now", [2, 18]), "The new item");
  assert.equal(visibleWords(p, "before", [2, 18]), "The old item");
  assert.equal(visibleWords(p, "shown", [2, 18]), "The old new item");
  assert.equal(allegationWords(row(2, "2", { text: "None", marks: { struck: [[0, 4]], underlined: [] } })), "");
});
