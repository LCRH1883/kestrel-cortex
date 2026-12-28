import assert from "node:assert/strict";
import { test } from "node:test";
import { keepOpenRow } from "./keepOpenRow.ts";

test("a selected child pins its filtered-out parent without disturbing sorted matches", () => {
  const rows = [{ children: [1, 2] }, { children: [3] }, { children: [4] }];
  const matches = [rows[2], rows[1]];
  const shown = keepOpenRow(rows, matches, row => row.children.includes(2));
  assert.deepEqual(shown, [rows[0], rows[2], rows[1]]);
  assert.deepEqual(matches, [rows[2], rows[1]]);
});

test("an independently loaded open record never duplicates the server's matching row", () => {
  const open = [{ id: 3, label: "Detail" }];
  const matching = [{ id: 5, label: "First" }, { id: 3, label: "Result" }];
  assert.equal(keepOpenRow(open, matching, row => row.id === 3), matching);
  assert.deepEqual(keepOpenRow(open, [], row => row.id === 3), open);
  assert.equal(keepOpenRow([], matching, row => row.id === 9), matching);
});
