import assert from "node:assert/strict";
import { test } from "node:test";
import { inOwnOrder, MAX_ORDER, placeRows } from "./ownOrder.ts";

const list = ["a", "b", "c", "d", "e"];

test("placed rows come first and the rest keep the list's order", () => {
  assert.deepEqual(inOwnOrder(list, ["d", "gone", "b"], (k) => k), ["d", "b", "a", "c", "e"]);
  assert.deepEqual(inOwnOrder(list, [], (k) => k), list);
});

test("up, down, top and bottom move one row or several together", () => {
  assert.deepEqual(placeRows([], list, ["c"], "up"), ["a", "c", "b", "d", "e"]);
  assert.deepEqual(placeRows([], list, ["c"], "down"), ["a", "b", "d", "c", "e"]);
  assert.deepEqual(placeRows([], list, ["d", "b"], "top"), ["b", "d", "a", "c", "e"]);
  assert.deepEqual(placeRows([], list, ["a", "c"], "bottom"), ["b", "d", "e", "a", "c"]);
  assert.deepEqual(placeRows([], list, ["a"], "up"), list);
  assert.deepEqual(placeRows([], list, ["e"], "down"), list);
});

test("a drop lands above or below the row it is dropped on", () => {
  assert.deepEqual(placeRows([], list, ["e"], { before: "b" }), ["a", "e", "b", "c", "d"]);
  assert.deepEqual(placeRows([], list, ["a", "b"], { after: "d" }), ["c", "d", "a", "b", "e"]);
  assert.deepEqual(placeRows([], list, ["b"], { before: "b" }), list); // onto itself
});

test("under a filter a move passes the rows shown, and hidden rows keep their places", () => {
  assert.deepEqual(placeRows(list, ["a", "c", "e"], ["e"], "up"), ["a", "b", "e", "c", "d"]);
  assert.deepEqual(placeRows(list, ["b", "d"], ["d"], "top"), ["a", "d", "b", "c", "e"]);
});

test("an order never holds more than the server keeps", () => {
  const long = Array.from({ length: MAX_ORDER + 50 }, (_, i) => i);
  const moved = placeRows([], long, [MAX_ORDER + 10], "top");
  assert.equal(moved.length, MAX_ORDER);
  assert.equal(moved[0], MAX_ORDER + 10);
});
