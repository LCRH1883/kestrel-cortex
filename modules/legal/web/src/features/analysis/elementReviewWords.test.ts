import assert from "node:assert/strict";
import test from "node:test";
import { acceptBody, elementReviewWord, elementTree, isProposed } from "./elementReviewWords.ts";

test("a template element is proposed until accepted, in words", () => {
  assert.equal(isProposed("proposed"), true);
  assert.equal(isProposed("reviewed"), false);
  assert.equal(isProposed(undefined), false);
  assert.equal(elementReviewWord("proposed"), "Proposed");
  assert.equal(elementReviewWord("reviewed"), "Reviewed");
  assert.equal(elementReviewWord(null), null);
});

test("accepting sends reviewed at the revision the user saw", () => {
  assert.deepEqual(acceptBody({ revision: 4 }), { revision: 4, review_status: "reviewed" });
});

test("elements are listed parent first, children indented, in their order", () => {
  const rows = [
    { id: 3, parent_id: 1, order: 1, label: "Consideration" },
    { id: 1, parent_id: null, order: 0, label: "A contract existed" },
    { id: 4, parent_id: null, order: 1, label: "Its terms" },
    { id: 2, parent_id: 1, order: 0, label: "Offer and acceptance" },
  ];
  assert.deepEqual(elementTree(rows).map(({ row, depth }) => [row.label, depth]), [
    ["A contract existed", 0], ["Offer and acceptance", 1], ["Consideration", 1], ["Its terms", 0],
  ]);
});
