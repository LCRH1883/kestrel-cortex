import assert from "node:assert/strict";
import { test } from "node:test";
import { defaultSummaryProfile, madeByWords, olderWords, summariseWords, summaryProfiles, type DocumentSummary } from "./summaryWords.ts";

const profiles = [
  { id: 1, name: "Hosted", destination: "hosted_ai", enabled: true, is_default: true },
  { id: 2, name: "Local", destination: "local_ai", enabled: true },
  { id: 3, name: "Off", destination: "local_ai", enabled: false },
];

test("items marked not for court offer local models only", () => {
  assert.deepEqual(summaryProfiles(profiles, true).map((p) => p.id), [2]);
  assert.deepEqual(summaryProfiles(profiles, false).map((p) => p.id), [1, 2]);
  assert.equal(defaultSummaryProfile(summaryProfiles(profiles, false))?.id, 1);
  assert.equal(defaultSummaryProfile(summaryProfiles(profiles, true))?.id, 2);
  assert.equal(defaultSummaryProfile([]), null);
});

const summary: DocumentSummary = {
  id: 1, version: 1, text: "x", provider_name: "Local", model_id: "llama", destination: "local_ai", partial: false,
  made_by: "pat", made_at: "2026-12-20T10:00:00Z", ai_written: true,
};

test("a summary is always marked AI-written, and an older version asks to summarise again", () => {
  assert.equal(madeByWords(summary), "AI-written · llama · on this computer");
  const state = { label: "EV-1", version: 2, summary: null, older: summary, local_only: false };
  assert.equal(summariseWords(state), "Summarise again");
  assert.match(olderWords(state), /version 1\. The document now has version 2/);
  assert.equal(summariseWords({ ...state, older: null }), "Summarise");
});
