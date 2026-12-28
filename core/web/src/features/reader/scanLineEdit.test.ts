import assert from "node:assert/strict";
import test from "node:test";
import { newRetryConflict, lineLanguageHint, clearConflicts, conflictingMarks, editLine, readingChoices, reviewTarget, scanDraft, toggleMark, usableReading, verifyPosition } from "./scanLineEdit.ts";

const suggestions = [{ line: 0 }, { line: 1 }, { line: 0 }];
const draft = { ...scanDraft(), edits: { 0: "대금 due", 1: "Order" }, accepted: [0, 1, 2], undo: {} };

test("using and undoing a second reading preserves other lines and requires fresh mark review", () => {
  const used = editLine(draft, 0, "대금 paid", suggestions, draft.edits[0]);
  assert.deepEqual(used.accepted, [1]);
  assert.equal(used.edits[0], "대금 paid");
  const restored = editLine({ ...used, accepted: [1, 2] }, 0, used.undo[0], suggestions);
  assert.deepEqual(restored, { ...draft, accepted: [1] });
});

test("typing retires undo only for the edited line", () => {
  const state = { ...draft, undo: { 0: "", 1: "old" } };
  assert.deepEqual(editLine(state, 1, "new", suggestions).undo, { 0: "" });
});

test("only a nonempty single line within the correction limit can be used", () => {
  for (const text of ["  ", "A\nB", "A\tB", "A".repeat(1001)]) assert.equal(usableReading(text), false);
  assert.equal(usableReading("6. 7. 대금 $1,250"), true);
});

test("previous word positions are optional and editing or undoing clears only the affected line", () => {
  const previous = { 0: 0, 1: 2 };
  const review = scanDraft(previous);
  assert.deepEqual(review.verified, previous);
  const cleared = verifyPosition(review, 0);
  assert.deepEqual(cleared.verified, { 1: 2 });
  assert.deepEqual(verifyPosition(cleared, 0, 0).verified, previous);
  const replacement = editLine(review, 1, "125 USD", [], "125 CAD");
  assert.deepEqual(replacement.verified, { 0: 0 });
  const restored = editLine(replacement, 1, replacement.undo[1]);
  assert.deepEqual(restored.verified, { 0: 0 });
  assert.deepEqual(previous, { 0: 0, 1: 2 });
});

test("mark preview and publication share choices without leaking unrelated edits or history", () => {
  const current = verifyPosition(draft, 1, 0);
  const before = readingChoices(current, true);
  assert.deepEqual(before, { corrections: draft.edits, marks: [0, 1, 2], verified_words: { 1: 0 } });
  const next = editLine(current, 1, "Updated", suggestions);
  assert.deepEqual(readingChoices(next, true), { corrections: next.edits, marks: [0, 2] });
  assert.deepEqual(before.verified_words, { 1: 0 });
  assert.deepEqual(readingChoices(next, false), { corrections: next.edits });
  assert.deepEqual(readingChoices(scanDraft(), false), {});
  assert.deepEqual(readingChoices(current, false, "Page"), { transcript: "Page" });
});

test("a conflict can clear just the selected suggestion, including the first mark on the first line", () => {
  const target = reviewTarget({ review_line: 0, review_suggestion: 0 }, 2, suggestions, draft.accepted);
  assert.deepEqual(target, { line: 0, suggestion: 0 });
  assert.deepEqual(toggleMark(draft, target!.suggestion!, false), { ...draft, accepted: [1, 2] });
  assert.deepEqual(draft.accepted, [0, 1, 2]);
});

test("stale suggestions cannot clear choices on other lines", () => {
  for (const line of [-1, "0", 1.5, 2]) {
    assert.equal(reviewTarget({ review_line: line }, 2, suggestions, draft.accepted), undefined);
  }
  for (const id of [1, 2, 4, undefined]) {
    assert.deepEqual(reviewTarget({ review_line: 0, review_suggestion: id }, 2, suggestions, [0, 1]),
      { line: 0, suggestion: undefined });
  }
});

test("clear all removes only the reported selections and preserves text, undo and verified positions", () => {
  const state = { ...draft, accepted: [2, 1, 0], verified: { 1: 0 }, undo: { 0: "old" } };
  const issue = { review_line: 0, review_suggestion: 0, review_conflicts: [0, 2] };
  const ids = conflictingMarks(issue, 2, suggestions, state.accepted);
  assert.deepEqual(ids, [0, 2]);
  assert.deepEqual(clearConflicts(state, ids), { ...state, accepted: [1] });
  assert.deepEqual(state.accepted, [2, 1, 0]);
});

test("stale and incomplete conflict lists never offer bulk removal", () => {
  const issue = { review_line: 0, review_suggestion: 0 };
  for (const list of [undefined, [0, 0], [0, 9], [2, 0], [0, 1], [0, "2"]]) {
    assert.deepEqual(conflictingMarks({ ...issue, review_conflicts: list }, 2, suggestions, [0, 2]), [0]);
  }
  assert.deepEqual(conflictingMarks({ ...issue, review_conflicts: [0, 2] }, 2, suggestions, [2]), []);
});

function mixedLine(text: string, uncertain: string, confidence: number | null = .71) {
  return text.split(" ").map(word => ({ text: word, confidence: word === uncertain ? confidence : .96 }));
}

test("one uncertain word inside confident text offers the surrounding language", () => {
  assert.equal(lineLanguageHint(mixedLine("회 사 는 HSS 받지 않았다.", "HSS")), "ko");
  assert.equal(lineLanguageHint(mixedLine("The buyer did 가 pay today.", "가")), "en");
  assert.equal(lineLanguageHint(mixedLine("회사는 ‘HSS’ 받지 않았다.", "‘HSS’")), "ko");
});

test("identifiers, currencies and multiple foreign words do not prompt a language switch", () => {
  for (const word of ["USD", "CAD", "GST", "A", "INV-15", "ABC123", "abc@example.org", "서울ABC", "125"]) {
    assert.equal(lineLanguageHint(mixedLine("회사는 " + word + " 받지 않았다.", word)), undefined, word);
  }
  assert.equal(lineLanguageHint(mixedLine("회사는 Blue Sky 물품을 받았다.", "Blue")), undefined);
  assert.equal(lineLanguageHint(mixedLine("회사 HSS 는", "HSS")), undefined);
  assert.equal(lineLanguageHint(mixedLine("HSS 회사는 대금을 받았다.", "HSS")), undefined);
});

test("a reliable, unscored or weakly supported language change stays unflagged", () => {
  for (const score of [.85, .99, null]) {
    assert.equal(lineLanguageHint(mixedLine("회사는 HSS 받지 않았다.", "HSS", score)), undefined);
  }
  assert.equal(lineLanguageHint(mixedLine("회사는 HSS 받지 않았다.", "HSS").map(w => ({ ...w, confidence: .6 }))), undefined);
  assert.equal(lineLanguageHint([]), undefined);
});

test("only a new usable conflict on the selected line requires confirmation again", () => {
  const prior = { 0: { ko: "대금을 못 받았다" }, 1: { en: "Not paid" } };
  assert.equal(newRetryConflict(prior, 0, "Paid", "Not paid"), true);
  assert.equal(newRetryConflict(prior, 0, "Paid", "Paid"), false);
  assert.equal(newRetryConflict(prior, 0, "Paid", "대금을 못 받았다"), false);
  assert.equal(newRetryConflict(prior, 0, "Paid", ""), false);
  assert.equal(newRetryConflict(prior, 1, "Not paid", "Paid"), true);
});
