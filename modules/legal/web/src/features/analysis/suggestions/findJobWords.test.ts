import assert from "node:assert/strict";
import { test } from "node:test";
import { latestRunFor, runLine } from "./findJobWords.ts";
import type { SuggestionRun } from "./types.ts";

const run = (over: Partial<SuggestionRun>): SuggestionRun => ({
  run_id: "r", status: "done", profile: null, scope: { kind: "claim", id: "A1" }, created_count: 0, error: "",
  created_at: "2026-12-16T00:00:00Z", finished_at: null, ...over,
});

test("the latest run is the newest one for the same scope", () => {
  const runs = [run({ run_id: "e", scope: { kind: "event", id: 7 } }), run({ run_id: "a2" }), run({ run_id: "a1" })];
  assert.equal(latestRunFor(runs, { kind: "claim", id: "A1" })?.run_id, "a2");
  assert.equal(latestRunFor(runs, { kind: "event", id: "7" })?.run_id, "e");
  assert.equal(latestRunFor(runs, { kind: "incident", id: "I1" }), undefined);
});

test("a run is described in plain words", () => {
  assert.equal(runLine(run({ status: "queued" })), "Waiting to start");
  assert.equal(runLine(run({ status: "running" })), "Looking…");
  assert.equal(runLine(run({ status: "failed", error: "no model" })), "Failed: no model");
  assert.equal(runLine(run({ created_count: 0 })), "Finished: nothing new found");
  assert.equal(runLine(run({ created_count: 1 })), "Finished: 1 suggestion to review");
  assert.equal(runLine(run({ created_count: 3 })), "Finished: 3 suggestions to review");
});
