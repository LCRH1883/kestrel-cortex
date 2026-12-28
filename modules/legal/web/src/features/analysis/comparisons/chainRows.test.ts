import assert from "node:assert/strict";
import { test } from "node:test";
import { chainRows, pairCount, type ChainPair } from "./chainRows.ts";

const pair = (left: number | null, right: number | null, p: Partial<ChainPair> = {}): ChainPair =>
  ({ left, right, because: null, date: null, days_apart: null, hint: null, file: null, page: null, only: null, ...p });
const events = (...ids: number[]) => ids.map((event_id) => ({ event_id }));
const ids = (rows: ReturnType<typeof chainRows>) => rows.map((r) => [r.left?.event_id ?? null, r.right?.event_id ?? null, !!r.pair]);

test("rows keep the server's order and pairs", () => {
  const pairs = [pair(1, null, { only: "left" }), pair(2, 9, { because: "alternative" }), pair(null, 8, { only: "right" })];
  assert.deepEqual(ids(chainRows(events(1, 2), events(8, 9), pairs)), [[1, null, true], [2, 9, true], [null, 8, true]]);
  assert.equal(pairCount(pairs), 1);
});

test("without pairs every event is still shown, with no mark", () => {
  assert.deepEqual(ids(chainRows(events(1, 2), events(8))), [[1, null, false], [2, null, false], [null, 8, false]]);
});

test("an event that changed in between is shown unmarked, never lost", () => {
  assert.deepEqual(ids(chainRows(events(1), events(8), [pair(1, 7, { because: "shared_passage" })])), [[1, null, false], [null, 8, false]]);
});
