import assert from "node:assert/strict";
import test from "node:test";
import { fitPills } from "./fitPills.ts";

const widths = [60, 70, 60, 50, 80];

test("every tab shows when there is room, or before the panel is measured", () => {
  assert.deepEqual(fitPills(widths, 0, 400), [0, 1, 2, 3, 4]);
  assert.deepEqual(fitPills(widths, 0, 0), [0, 1, 2, 3, 4]);
  assert.deepEqual(fitPills([], -1, 100), []);
});

test("tabs that do not fit are left out, and the open one takes the last place", () => {
  assert.deepEqual(fitPills(widths, 0, 200), [0, 1, 2]);
  assert.deepEqual(fitPills(widths, 4, 220), [0, 1, 4]);
  assert.deepEqual(fitPills(widths, 4, 90), [4]);
});

test("one tab always shows, however narrow the panel is", () => {
  assert.deepEqual(fitPills(widths, 0, 20), [0]);
  assert.deepEqual(fitPills(widths, -1, 20), [0]);
});
