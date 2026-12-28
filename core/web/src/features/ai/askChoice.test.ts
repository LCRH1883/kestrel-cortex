import assert from "node:assert/strict";
import { test } from "node:test";
import { answerModelWords, askBody, choiceSummary, cleanChoice, effortChoices, fastAllowed, hasOptions, modelChoices, NO_CHOICE } from "./askChoice.ts";

const claude = {
  id: 3,
  model_id: "claude-sonnet-4-6",
  reasoning_effort: "medium" as const,
  models: ["claude-opus-4-6", "claude-sonnet-4-6", "opus"],
  supports_reasoning: true,
  reasoning_efforts: ["low" as const, "medium" as const, "high" as const, "max" as const],
  supports_fast: true,
  fast_models: ["claude-opus-4-6", "opus"],
  fast_label: "Claude fast mode (Opus)",
};
const local = { id: 9, model_id: "llama3", models: [], supports_reasoning: false, reasoning_efforts: [], supports_fast: false, fast_models: [] };

test("only what the service supports is offered, without repeating its default model", () => {
  assert.deepEqual(modelChoices(claude), ["claude-opus-4-6", "opus"]);
  assert.deepEqual(effortChoices(claude), ["low", "medium", "high", "max"]);
  assert.deepEqual(effortChoices(local), []);
  assert.ok(hasOptions(claude));
  assert.ok(!hasOptions(local));
});

test("fast mode follows the service's fast models", () => {
  assert.ok(!fastAllowed(claude, ""), "default sonnet is not a fast model");
  assert.ok(fastAllowed(claude, "claude-opus-4-6"));
  assert.ok(fastAllowed({ ...claude, fast_models: [] }, ""));
  assert.ok(!fastAllowed(local, "llama3"));
});

test("a choice the service does not offer is dropped", () => {
  assert.deepEqual(cleanChoice(claude, { modelId: "gpt-5.4", effort: "xhigh", fast: true }), NO_CHOICE);
  assert.deepEqual(cleanChoice(claude, { modelId: "opus", effort: "high", fast: true }), { modelId: "opus", effort: "high", fast: true });
});

test("the folded summary says the current choice in words", () => {
  assert.equal(choiceSummary(claude, NO_CHOICE), "Model: claude-sonnet-4-6 (default) · Effort: medium (default)");
  assert.equal(choiceSummary(claude, { modelId: "opus", effort: "max", fast: true }), "Model: opus · Effort: maximum · Fast mode on");
  assert.equal(choiceSummary({ ...local, model_id: "" }, NO_CHOICE), "Model: default");
});

test("model, effort and fast mode are sent only when set", () => {
  assert.deepEqual(askBody("  Why?  ", claude, ["EV-0001"]), { question: "Why?", profile_id: 3, labels: ["EV-0001"] });
  assert.deepEqual(askBody("Why?", claude, [], { modelId: "opus", effort: "high", fast: true }), {
    question: "Why?",
    profile_id: 3,
    labels: [],
    model_id: "opus",
    reasoning_effort: "high",
    fast_mode: true,
  });
  assert.deepEqual(askBody("Why?", claude, [], { modelId: "", effort: "", fast: true }), { question: "Why?", profile_id: 3, labels: [] });
  assert.deepEqual(askBody("Why?", null, []), { question: "Why?", profile_id: null, labels: [] });
});

test("an answer names the model it came from", () => {
  assert.equal(answerModelWords({ model_id: "" }), "");
  assert.equal(answerModelWords({ model_id: "opus", reasoning_effort: "xhigh", fast_mode: true }), "opus, extra high effort, fast mode");
});
