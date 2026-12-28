import assert from "node:assert/strict";
import { test } from "node:test";
import {
  bookmarkRows, canNestUnder, DWELL_MS, outlineRows, PageSeenTracker, reviewedText,
} from "./readingProgress.ts";

test("a page counts as seen only after it stayed on screen for the dwell time", () => {
  const t = new PageSeenTracker();
  t.show(1, 0);
  t.show(2, DWELL_MS - 1); // page 1 left too early
  t.tick(DWELL_MS * 2);
  assert.deepEqual(t.take(), [2]);
  assert.equal(t.lastPage, 2);
  t.show(3, DWELL_MS * 3);
  t.show(null, DWELL_MS * 4); // hidden: page 3 had its second
  assert.deepEqual(t.take(), [3]);
  assert.deepEqual(t.take(), []);
});

test("pages already seen are not sent again, and a failed send is retried", () => {
  const t = new PageSeenTracker([1]);
  t.show(1, 0);
  t.tick(DWELL_MS);
  assert.deepEqual(t.take(), []);
  assert.equal(t.lastPage, 1); // still the resume point
  t.show(4, DWELL_MS);
  t.tick(DWELL_MS * 2);
  const sent = t.take();
  t.giveBack(sent);
  assert.deepEqual(t.take(), [4]);
});

test("reviewed text", () => {
  assert.equal(reviewedText(75), "75% read");
  assert.equal(reviewedText(null), "");
});

test("bookmarks come in reading order with their depth; orphans go to the top", () => {
  const b = (id: number, parent: number | null, position: number, page = 1) =>
    ({ id, parent, title: `B${id}`, page, position });
  const rows = bookmarkRows([b(3, 1, 1), b(1, null, 0), b(2, 1, 0), b(4, 2, 0), b(5, 99, 1)]);
  assert.deepEqual(rows.map((r) => [r.item.id, r.depth]), [[1, 1], [2, 2], [4, 3], [3, 2], [5, 1]]);
  assert.equal(canNestUnder(rows, 2), true);
  assert.equal(canNestUnder(rows, 4), false); // already at level 3
});

test("a PDF outline flattens with depth", () => {
  const rows = outlineRows([
    { title: "Part 1", page: 1, children: [{ title: "1.1", page: 2, children: [] }] },
    { title: "Part 2", page: null, children: [] },
  ]);
  assert.deepEqual(rows.map((r) => [r.item.title, r.depth]), [["Part 1", 1], ["1.1", 2], ["Part 2", 1]]);
});
