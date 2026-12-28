import assert from "node:assert/strict";
import test from "node:test";
import { acceptWords, isWorking, readWords, sourceWords, whyPayload, type WhySuggestionState } from "./suggestedWhy.ts";

const payload = { why: "Alex says so.", yours: "", sentences: [{ text: "Alex says so.", sources: [0] }], read: 2, of: 2 };

test("a sentence without a passage is never shown", () => {
  assert.ok(whyPayload(payload));
  assert.equal(whyPayload({ ...payload, sentences: [{ text: "Alex says so.", sources: [] }] }), null);
  assert.equal(whyPayload({}), null);
  assert.equal(whyPayload(null), null);
});

test("words already written are added to, not accepted over", () => {
  assert.equal(acceptWords(whyPayload(payload)!), "Accept");
  assert.equal(acceptWords(whyPayload({ ...payload, yours: "Mine." })!), "Add to mine");
});

test("it says when not everything was read", () => {
  assert.equal(readWords(whyPayload(payload)!), "");
  assert.equal(readWords(whyPayload({ ...payload, read: 10, of: 23 })!), "AI read 10 of the 23 passages about them.");
});

test("it waits only while a reading is under way", () => {
  const state = (status: string, suggestion: unknown = null) =>
    ({ can_ask: true, run: { id: "a", status, error: "" }, suggestion }) as WhySuggestionState;
  assert.equal(isWorking(state("queued")), true);
  assert.equal(isWorking(state("running")), true);
  assert.equal(isWorking(state("failed")), false);
  assert.equal(isWorking(state("running", {})), false);
  assert.equal(isWorking(undefined), false);
});

test("a source is named with its page when it has one", () => {
  assert.equal(sourceWords({ label: "EV-0001", page: 3 }), "EV-0001, p. 3");
  assert.equal(sourceWords({ label: "EV-0001", page: null }), "EV-0001");
});
