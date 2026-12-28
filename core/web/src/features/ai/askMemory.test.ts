import assert from "node:assert/strict";
import { test } from "node:test";
import { NO_CHOICE } from "./askChoice.ts";
import { rememberAsk, rememberedChoice, rememberedProfile } from "./askMemory.ts";

const store = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
};

test("remembers the last service and each service's own choice, per user", () => {
  const s = store();
  assert.equal(rememberedProfile(s, "sam"), null);
  assert.deepEqual(rememberedChoice(s, "sam", 1), NO_CHOICE);
  rememberAsk(s, "sam", 1, { modelId: "claude-opus-5-5", effort: "high", fast: true });
  rememberAsk(s, "sam", 2, { modelId: "", effort: "low", fast: false });
  assert.equal(rememberedProfile(s, "sam"), 2);
  assert.deepEqual(rememberedChoice(s, "sam", 1), { modelId: "claude-opus-5-5", effort: "high", fast: true });
  assert.deepEqual(rememberedChoice(s, "sam", 2), { modelId: "", effort: "low", fast: false });
  assert.equal(rememberedProfile(s, "alex"), null, "another user starts from the defaults");
});

test("bad or missing storage means defaults, never an error", () => {
  const s = store();
  s.m.set("caseorg:ai:ask:sam", "{not json");
  assert.equal(rememberedProfile(s, "sam"), null);
  assert.deepEqual(rememberedChoice(s, "sam", 1), NO_CHOICE);
  s.m.set("caseorg:ai:ask:sam", JSON.stringify({ profile: 3, choices: { 3: { modelId: 7, fast: "yes" } } }));
  assert.deepEqual(rememberedChoice(s, "sam", 3), NO_CHOICE);
  assert.equal(rememberedProfile(undefined, "sam"), null);
  rememberAsk(undefined, "sam", 1, NO_CHOICE);
  assert.equal(rememberedProfile(s, ""), null, "no user, nothing remembered");
});
