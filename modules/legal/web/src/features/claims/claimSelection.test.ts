import assert from "node:assert/strict";
import test from "node:test";
import { claimSelection } from "./claimSelection.ts";

const claims = Array.from({ length: 50 }, (_, i) => ({ local_id: "A" + (i + 1) }));

test("an open claim excluded by saved filters precedes the sorted matches for arrow navigation", () => {
  const matches = claims.slice(2).reverse();
  const { pinned, visible, selectedIndex } = claimSelection(claims, matches, "A2");
  assert.equal(pinned, claims[1]);
  assert.equal(visible[selectedIndex], claims[1]);
  assert.equal(visible[selectedIndex + 1], matches[0]);
  assert.deepEqual(visible.slice(1), matches);
  assert.equal(matches.length, 48);
});

test("clearing filters restores the original position and absent records are never added", () => {
  assert.deepEqual(claimSelection(claims, claims, "A2"), { pinned: undefined, visible: claims, selectedIndex: 1 });
  assert.deepEqual(claimSelection(claims, [], "A51"), { pinned: undefined, visible: [], selectedIndex: -1 });
});
