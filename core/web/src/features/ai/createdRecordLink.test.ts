import assert from "node:assert/strict";
import { test } from "node:test";
import { createdRecordUrl } from "./createdRecordLink.ts";

test("each kind of created record links to its own screen", () => {
  assert.equal(createdRecordUrl("C1", "drafts.WorkingDocument", "7"), "/c/C1/drafts/7");
  assert.equal(createdRecordUrl("C1", "chronology.Event", "17"), "/c/C1/chronology?event=17");
  assert.equal(createdRecordUrl("C1", "chronology.Event", ""), null);
  assert.equal(createdRecordUrl("C1", "task", "12"), "/c/C1/tasks?id=12");
  assert.equal(createdRecordUrl("C1", "citations.SourceComment", "2", {
    anchor_id: 4, label: "EV-0043", version: 2, page: 5,
  }), "/c/C1/read/EV-0043?v=2&page=5&anchor=4");
  assert.equal(createdRecordUrl("C1", "court_date", "3"), "/c/C1/court-timeline?date=3");
  assert.equal(createdRecordUrl("C1", "court_date", null), "/c/C1/court-timeline");
  assert.equal(createdRecordUrl("C1", "cases.ClaimIssue", "40", { local_id: "A4" }), "/c/C1/claims/A4");
  assert.equal(createdRecordUrl("C1", "cases.Position", "9", { claim_local_id: "A2" }), "/c/C1/claims/A2?position=9");
  assert.equal(createdRecordUrl("C1", "arguments.EvidenceUse", "15", { claim_local_id: "A2" }), "/c/C1/claims/A2?use=15");
  assert.equal(createdRecordUrl("C1", "review.ItemTag", "5", { label: "EV-0042" }), "/c/C1/evidence/EV-0042");
  assert.equal(createdRecordUrl("C1", "ai.DocumentTranslation", "u", { label: "EV-0043", version: 2, page: 5 }),
    "/c/C1/read/EV-0043?v=2&page=5");
  assert.equal(createdRecordUrl("C1", "ai.Snippet", "8"), "/c/C1/suggestions?show=all&sel=snippet:8");
});

test("without what it needs, or for an unknown kind, there is no link", () => {
  assert.equal(createdRecordUrl("C1", "cases.ClaimIssue", "40"), null); // accepted before summaries were kept
  assert.equal(createdRecordUrl("C1", "citations.SourceComment", "2", { anchor_id: 4 }), null);
  assert.equal(createdRecordUrl("C1", "", "1"), null);
  assert.equal(createdRecordUrl("C1", "task", ""), null);
});
