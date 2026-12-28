import assert from "node:assert/strict";
import { test } from "node:test";
import { STEP_COUNT, stepOf } from "./steps.ts";

test("each step counts one further, and a decided or resolved application is done", () => {
  assert.deepEqual(["preparing", "served", "set", "heard"].map((s) => stepOf(s).done), [1, 2, 3, 4]);
  assert.equal(stepOf("decided").done, STEP_COUNT);
  assert.equal(stepOf("resolved").done, STEP_COUNT);
});

test("an adjourned or withdrawn application is on no step", () => {
  assert.equal(stepOf("adjourned").done, 0);
  assert.equal(stepOf("withdrawn").done, 0);
});
