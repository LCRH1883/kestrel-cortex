import assert from "node:assert/strict";
import test from "node:test";
import { checkText, ownWordsNote, stateText } from "./originWords.ts";

test("an unanswered suggestion says it is suggested and changes no count", () => {
  assert.match(stateText({ group: null, counted_once: false }), /^Suggested: counted separately/);
  assert.match(stateText({ group: "SO2", group_status: "proposed", counted_once: false }), /^Suggested, in SO2: counted separately/);
  assert.match(stateText({ group: "SO1", group_status: "reviewed", counted_once: false }), /as one source/);
  assert.match(stateText({ group: "SO3", group_status: "independent", counted_once: false }), /as separate sources/);
});

test("the check says what is left and what failed", () => {
  assert.match(checkText({ total: 9, checked: 4, failed: 0 }), /4 of 9/);
  assert.match(checkText({ total: 9, checked: 9, failed: 2 }), /All 9 .* 2 could not be compared/);
});

test("words of its own are pointed out before accepting", () => {
  const items = [{ id: 1, label: "EV-0002", title: "" }, { id: 2, label: "EV-0001", title: "" }];
  assert.match(ownWordsNote({ own_words: 12, items }) ?? "", /EV-0002 also has about 12 words/);
  assert.equal(ownWordsNote({ own_words: 0, items }), null);
});
