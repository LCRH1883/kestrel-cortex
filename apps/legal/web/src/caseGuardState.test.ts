import assert from "node:assert/strict";
import { test } from "node:test";
import { caseGuardState } from "./caseGuardState.ts";

test("a case code is only called missing after a fresh look at the case list", () => {
  assert.equal(caseGuardState(undefined, undefined, false), "ok");
  assert.equal(caseGuardState("C1", undefined, false), "checking");
  assert.equal(caseGuardState("C1", ["C1", "C2"], false), "ok");
  assert.equal(caseGuardState("NEW", ["C1"], false), "checking");
  assert.equal(caseGuardState("NOPE", ["C1"], true), "missing");
});
