import assert from "node:assert/strict";
import test from "node:test";
import { storedMarkRuns, scanMarkPreview, scanSources, selectScanWord } from "./scanMarkPreview.ts";

const tokens = ["6-", "7.", "대금", "due."].map((text) => ({ text }));

test("number marks stay on the corrected numbers after new spacing and words", () => {
  const text = "6.  7. 대금 was due.";
  const { words, positions, parts } = scanMarkPreview(tokens, text);
  assert.equal(parts.join(""), text);
  assert.equal(words[positions.get(0)!], "6.");
  assert.equal(words[positions.get(1)!], "7.");
  assert.equal(words[positions.get(3)!], "due.");
});

test("changed, duplicated and missing digits cannot receive a suggested strike", () => {
  for (const text of ["7. 대금 due.", "8. 7. 대금 due.", "6. 6. 7. 대금 due."]) {
    assert.equal(scanMarkPreview(tokens, text).positions.has(0), false);
  }
});

test("a new word before the pair shifts the preview positions", () => {
  const preview = scanMarkPreview(tokens, "추가 6- 7. 대금 due.");
  assert.equal(preview.positions.get(1), 2);
});

test("correcting an amount flags affected cells and restoring it clears the warning", () => {
  const rows = [["합계", "125.00"], ["Paid", "USD"]].map(row => row.map(text => ({ text })));
  const lines = [{ start: 0, end: 10 }, { start: 11, end: 19 }];
  const page = (edits: Record<number, string>) => scanSources(rows, lines, "합계 1250.00\nPaid USD",
    edits);
  assert.equal(page({}).changed, true);
  assert.equal(page({}).needsReview([0]), false);
  assert.equal(page({}).needsReview([0, 1]), true);
  assert.equal(page({ 0: "합계  125.00" }).changed, false);
  assert.equal(page({ 0: "합계 1 250.00" }).needsReview([0]), true);
  assert.equal(page({ 0: "합계 1 250.00" }).needsReview([2, 3]), false);
  assert.equal(page({}).needsReview([99]), true);
});

test("word selection uses browser offsets after non-BMP characters, new words and repeated spaces", () => {
  const text = "𠀀 대금  125.00";
  const row = ["𠀀", "대금", "125.00"].map(text => ({ text }));
  const lines = [{ start: 0, end: Array.from(text).length }];
  const edited = "추가 " + text;
  for (const current of [text, edited]) {
    const source = scanSources([row], lines, text, current === text ? {} : { 0: current });
    const range = source.selection(0, 2)!;
    assert.equal(current.slice(range.start, range.end), "125.00");
  }
});

test("changed punctuation, missing words and ambiguous amounts have no editable selection", () => {
  const row = ["6-", "125", "125"].map(text => ({ text }));
  const page = (value: string) => scanSources([row], [{ start: 0, end: 10 }], "6- 125 125", { 0: value });
  assert.deepEqual(page("6- 125 125").selection(0, 2), { start: 7, end: 10 });
  assert.equal(page("6. 125 125").selection(0, 0), undefined);
  assert.equal(page("6- 125").selection(0, 1), undefined);
  assert.equal(page("6- 125").selection(0, 2), undefined);
  assert.equal(page("6- 125 150").selection(0, 2), undefined);
});

test("only a matching, editable input receives focus and a selection", () => {
  const events: string[] = [];
  const current = "합계 120.00";
  const input = {
    value: current,
    focus() { events.push("focus"); },
    setSelectionRange(start: number, end: number) { events.push(this.value.slice(start, end)); },
  };
  const range = { start: 3, end: 9 };
  selectScanWord(undefined, current, range);
  selectScanWord(input, current, undefined);
  selectScanWord(input, "합계 125.00", range);
  assert.deepEqual(events, []);
  selectScanWord(input, current, range);
  assert.deepEqual(events, ["focus", "120.00"]);
  input.focus = () => { input.value = "합계 125.00"; };
  selectScanWord(input, current, range);
  assert.deepEqual(events, ["focus", "120.00"]);
});

test("offer position verification only for one unique replacement with a matching word count", () => {
  const row = ["대금", "125.00", "USD"].map(text => ({ text }));
  const page = (text: string) => scanSources([row], [{ start: 0, end: 13 }], "대금 125.00 USD", { 0: text });
  assert.equal(page("대금  125.00 USD").lineOnly.size, 0);
  assert.deepEqual(page("대금 1250.00 USD").replacements.get(0),
    { index: 1, original: "125.00", corrected: "1250.00" });
  for (const text of ["합계 1250.00 USD", "대금 USD USD", "대금 1250.00", "대금 1250.00 CAD USD"]) {
    assert.equal(page(text).lineOnly.has(0), true);
    assert.equal(page(text).replacements.size, 0);
  }
});

test("stored marks split cleanly at adjacent numbers and across OCR lines", () => {
  const text = "𠀀 6.7. 대금\ndue";
  const runs = storedMarkRuns(text, { struck: [[2, 4], [7, 13]], underlined: [[4, 6]] });
  assert.equal(runs().map(r => r.text).join(""), text);
  assert.deepEqual(runs(2, 6), [
    { text: "6.", struck: true, underlined: false },
    { text: "7.", struck: false, underlined: true },
  ]);
  assert.deepEqual(runs(10, 13), [{ text: "due", struck: true, underlined: false }]);
});
