import assert from "node:assert/strict";
import { test } from "node:test";
import { answersFor, pairState, pollSuggestion, suggestedFor, SUGGESTION_GIVE_UP_MS, type PairAnswer } from "./pairAnswers.ts";

const row = (id: number, first: number, second: number, more: Partial<PairAnswer> = {}): PairAnswer =>
  ({ id, first, second, answer: "agrees", reason: "", by: "Alex", at: "2026-01-05T12:00:00Z", changed: false, ...more });

test("a pair is the same pair whichever statement is on the left", () => {
  const all = [row(4, 2, 1, { answer: "conflicts" }), row(3, 1, 3), row(2, 1, 2)];
  assert.deepEqual(answersFor(all, 1, 2).map((a) => a.id), [4, 2]);
  assert.deepEqual(answersFor(all, 2, 1).map((a) => a.id), [4, 2]);
  assert.equal(pairState(answersFor(all, 1, 2)).words, "They conflict");
});

test("no answer, and an answer on words that changed, never read as an answer", () => {
  assert.equal(pairState([]).words, "Not compared yet");
  const state = pairState([row(2, 1, 2, { changed: true }), row(1, 1, 2)]);
  assert.deepEqual([state.words, state.tone], ["Check again", "warn"]);
});

test("a suggestion belongs to its pair in either order, and the page stops looking for one", () => {
  const all = [{ id: "SG1", revision: 1, first: 1, second: 3, answer: "conflicts" as const, note: "" }];
  assert.equal(suggestedFor(all, 3, 1)?.id, "SG1");
  assert.equal(suggestedFor(all, 1, 2), undefined);
  assert.equal(pollSuggestion({ state: "waiting" }, 0, 10), 2000);
  assert.equal(pollSuggestion({ state: "waiting" }, 0, SUGGESTION_GIVE_UP_MS), false);
  assert.equal(pollSuggestion({ state: "none" }, 0, 10), false);
});
