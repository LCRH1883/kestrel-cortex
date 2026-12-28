import assert from "node:assert/strict";
import test from "node:test";
import { chatReaderTarget } from "./chatReaderTarget.ts";

const anchor = { id: 24, label: "EV-2042", version: 2, run: { id: 99, generation: 3 } };

test("a cold anchor link waits for validation and opens the cited chat generation", () => {
  assert.deepEqual(chatReaderTarget(anchor.label, 2, "24", { pending: true }), { state: "pending" });
  assert.deepEqual(chatReaderTarget(anchor.label, 2, "24", { pending: false, anchor }), {
    state: "ready", at: { v: 2, anchor: 24, gen: 3 },
  });
});

test("an invalid or cross-source passage is unavailable, and plain chat links still open", () => {
  for (const requested of ["bad", "0", "", "25", "9007199254740992"]) {
    assert.deepEqual(chatReaderTarget(anchor.label, 2, requested, { pending: false, anchor }), { state: "unavailable" });
  }
  assert.deepEqual(chatReaderTarget("OTHER", 2, "24", { pending: false, anchor }), { state: "unavailable" });
  assert.deepEqual(chatReaderTarget(anchor.label, 1, "24", { pending: false, anchor }), { state: "unavailable" });
  assert.deepEqual(chatReaderTarget(anchor.label, 2, "24", { pending: false }), { state: "unavailable" });
  assert.deepEqual(chatReaderTarget(anchor.label, 2, null, { pending: false }), { state: "ready", at: { v: 2 } });
});
