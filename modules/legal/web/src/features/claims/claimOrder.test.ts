import assert from "node:assert/strict";
import test from "node:test";
import { moveStep, moveTo } from "./claimOrder.ts";

test("move up and down swap one place and stop at the ends", () => {
  const ids = ["A1", "A2", "A3"];
  assert.deepEqual(moveStep(ids, "A3", -1), ["A1", "A3", "A2"]);
  assert.deepEqual(moveStep(ids, "A1", 1), ["A2", "A1", "A3"]);
  assert.equal(moveStep(ids, "A1", -1), ids);
  assert.equal(moveStep(ids, "A3", 1), ids);
  assert.equal(moveStep(ids, "A9", 1), ids);
});

test("dragging puts the claim where the target was", () => {
  const ids = ["A1", "A2", "A3", "A4"];
  assert.deepEqual(moveTo(ids, "A4", "A2"), ["A1", "A4", "A2", "A3"]);
  assert.deepEqual(moveTo(ids, "A1", "A3"), ["A2", "A3", "A1", "A4"]);
  assert.equal(moveTo(ids, "A2", "A2"), ids);
});
