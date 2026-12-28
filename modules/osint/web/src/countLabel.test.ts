import assert from "node:assert/strict";
import { test } from "node:test";
import { countLabel } from "./countLabel.ts";

test("workspace labels use the singular only for one", () => {
  assert.equal(countLabel(0, "suggestion"), "0 suggestions");
  assert.equal(countLabel(1, "suggestion"), "1 suggestion");
  assert.equal(countLabel(1, "possible connection"), "1 possible connection");
  assert.equal(countLabel(2, "possible conflict"), "2 possible conflicts");
  assert.equal(countLabel(2, "black box", "black boxes"), "2 black boxes");
});
