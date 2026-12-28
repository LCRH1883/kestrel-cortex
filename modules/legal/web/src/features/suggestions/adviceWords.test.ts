import assert from "node:assert/strict";
import { test } from "node:test";
import { ADVICE_GIVE_UP_MS, ADVICE_POLL_MS, adviceWords, aiUnsure, pollAdvice, wantsAdvice, withAiUnsure } from "./adviceWords.ts";

const link = { kind: "evidence_use", status: "pending", payload: { link_basis: 1, role: "context" } };

test("only an undecided evidence link that still waits gets a hint", () => {
  assert.equal(wantsAdvice(link), true);
  assert.equal(wantsAdvice({ ...link, status: "accepted" }), false);
  assert.equal(wantsAdvice({ ...link, accept_blocked: "The claim has changed." }), false);
  assert.equal(wantsAdvice({ ...link, payload: { link_basis: 1, role: "supports" } }), false);
  assert.equal(wantsAdvice({ ...link, payload: { role: "context" } }), false);
  assert.equal(wantsAdvice({ ...link, kind: "task" }), false);
});

test("it looks again only while the AI is reading, and gives up quietly", () => {
  assert.equal(pollAdvice({ state: "waiting" }, 0, 1000), ADVICE_POLL_MS);
  assert.equal(pollAdvice({ state: "waiting" }, 0, ADVICE_GIVE_UP_MS), false);
  for (const state of ["off", "ready", "none"] as const) assert.equal(pollAdvice({ state }, 0, 1000), false);
  assert.equal(pollAdvice(undefined, 0, 1000), false);
});

test("the words never sound certain", () => {
  assert.match(adviceWords("supports"), /may support/);
  assert.match(adviceWords("contradicts"), /may contradict/);
});

test("an unsure AI replaces the note about the direction, and only that one", () => {
  const note = (code: string) => ({ code, level: "note" as const, short: "Short.", text: "Text." });
  const found = [note("same_origin"), note("no_direction"), note("only_source")];
  assert.equal(aiUnsure({ state: "none", reason: "model_unsure" }), true);
  for (const advice of [undefined, { state: "none" }, { state: "off" }, { state: "waiting" }] as const) assert.equal(aiUnsure(advice), false);
  assert.deepEqual(withAiUnsure(found, true).map((c) => c.code), ["same_origin", "ai_unsure", "only_source"]);
  assert.match(withAiUnsure(found, true)[1].text, /was not sure if they support or contradict the fact/);
  assert.deepEqual(withAiUnsure(found, false), found);
  assert.deepEqual(withAiUnsure([note("only_source")], true).map((c) => c.code), ["only_source"]);
});
