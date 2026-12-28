import assert from "node:assert/strict";
import { it } from "node:test";
import { waitSeconds, waitWords } from "./signInWait.ts";

it("reads the wait only from a refused attempt", () => {
  assert.equal(waitSeconds({ status: 429, data: { retry_after: 14.2 } }), 15);
  assert.equal(waitSeconds({ status: 400, data: { retry_after: 14 } }), null);
  assert.equal(waitSeconds({ status: 429 }), null);
  assert.equal(waitSeconds(new Error("x")), null);
  assert.equal(waitSeconds(null), null);
});

it("says how long to wait", () => {
  assert.equal(waitWords(125), "Too many failed attempts. You can try again in 2:05.");
  assert.equal(waitWords(45), "Too many failed attempts. You can try again in 45 seconds.");
  assert.equal(waitWords(1), "Too many failed attempts. You can try again in 1 second.");
  assert.equal(waitWords(0), "You can try again now.");
});
