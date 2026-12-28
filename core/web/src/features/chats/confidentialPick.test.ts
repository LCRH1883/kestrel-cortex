// Run: node --test core/web/src/features/chats/confidentialPick.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { tickable, withTicked, type PickSection } from "./confidentialPick.ts";

const sections: PickSection[] = [
  { id: 1, status: "confidential", label: "Advice", ranges: [[3, 4], [20, 21]] },
  { id: 2, status: "ignore", label: "Small talk", ranges: [[6, 6]] },
  { id: 3, status: "confidential", label: "Later", ranges: [[40, 41]] },
];

describe("confidential sections in a filing", () => {
  it("lists only Confidential sections inside the chosen stretch, with their messages there", () => {
    assert.deepEqual(tickable(sections, [1, 2, 5, 7, 10], false), [{ id: 1, label: "Advice", seqs: [3, 4] }]);
    assert.deepEqual(tickable(sections, [1, 50], true).map(t => [t.id, t.seqs]), [[1, [3, 4, 20, 21]], [3, [40, 41]]]);
    assert.deepEqual(tickable(sections, [], false), []);
  });

  it("adds a section's messages only when ticked", () => {
    const ticks = tickable(sections, [1, 2, 5], false);
    assert.deepEqual(withTicked([1, 2, 5], ticks, []), [1, 2, 5]);
    assert.deepEqual(withTicked([5, 1, 2], ticks, [1]), [1, 2, 3, 4, 5]);
  });
});
