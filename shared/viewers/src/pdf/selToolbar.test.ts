import assert from "node:assert/strict";
import test from "node:test";
import { clampToolbarLeft } from "./selToolbar.ts";

test("the selection toolbar stays inside the visible part of the viewer", () => {
  // Fits where the selection starts.
  assert.equal(clampToolbarLeft(100, 300, 0, 800), 100);
  // Would run past the right edge: moves left until it fits.
  assert.equal(clampToolbarLeft(600, 300, 0, 800), 500);
  // Never starts left of what can be seen, even when the page is scrolled sideways.
  assert.equal(clampToolbarLeft(20, 300, 120, 900), 120);
  // Wider than the viewer: starts at the left edge (it wraps there).
  assert.equal(clampToolbarLeft(400, 900, 0, 600), 0);
});
