import assert from "node:assert/strict";
import { test } from "node:test";
import {
  changeChoices,
  createdRecordText,
  draftEditsView,
  editsChanged,
  historyRows,
  passageLink,
  passageStateWords,
  proposalStateWords,
} from "./decisionWords.ts";

test("states are shown in the Inbox's words", () => {
  assert.equal(passageStateWords("approved"), "Accepted");
  assert.equal(passageStateWords("stale"), "Out of date");
  assert.equal(passageStateWords("weird"), "weird");
  assert.equal(proposalStateWords("pending"), "Suggested");
  assert.equal(proposalStateWords("expired"), "Out of date");
});

test("a decided passage offers the other decision; out of date offers both; a suggestion none", () => {
  assert.deepEqual(changeChoices("approved").map((c) => c.label), ["Reject"]);
  assert.deepEqual(changeChoices("rejected").map((c) => c.label), ["Accept"]);
  assert.deepEqual(changeChoices("stale").map((c) => c.status), ["approved", "rejected"]);
  assert.deepEqual(changeChoices("candidate"), []);
});

test("review history reads old → new, or Edited when the state stayed", () => {
  const rows = historyRows([
    { id: 2, reviewer: "ann", previous_status: "approved", new_status: "approved", note: " typo ", created_at: "t2" },
    { id: 1, reviewer: "", previous_status: "candidate", new_status: "approved", note: "", created_at: "t1" },
  ]);
  assert.deepEqual(rows[0], { id: 2, who: "ann", at: "t2", change: "Edited (Accepted)", note: "typo" });
  assert.equal(rows[1].change, "Suggested → Accepted");
  assert.equal(rows[1].who, "Someone");
  assert.deepEqual(historyRows(undefined), []);
});

test("edits count only when the note or topics differ", () => {
  assert.equal(editsChanged({ explanation: "x", tags: ["a"] }, { explanation: " x ", tags: ["a"] }), false);
  assert.equal(editsChanged({ explanation: null, tags: null }, { explanation: "", tags: [] }), false);
  assert.equal(editsChanged({ explanation: "x", tags: ["a"] }, { explanation: "x", tags: ["a", "b"] }), true);
  assert.equal(editsChanged({ explanation: "x", tags: [] }, { explanation: "y", tags: [] }), true);
});

test("passage link and created record wording", () => {
  assert.equal(passageLink("C 1", 12), "/c/C%201/suggestions?show=all&sel=snippet:12");
  assert.equal(createdRecordText("chronology_event", "12"), "Chronology event 12");
  assert.equal(createdRecordText("claim", ""), "Claim");
  assert.equal(createdRecordText("", "3"), "");
  assert.equal(createdRecordText("cases.ClaimIssue", "40", { local_id: "A4" }), "Claim A4");
  assert.equal(createdRecordText("drafts.WorkingDocument", "7"), "Draft 7");
  assert.equal(createdRecordText("review.ItemTag", "5", { label: "EV-0042" }), "Tag EV-0042");
});

test("suggested edits to a draft, as the Inbox lists them", () => {
  const payload = {
    draft: 12,
    draft_title: "Reply",
    revision: 3,
    edits: [{ find: "failed to pay", replace: "did not pay", reason: "Plainer." }, { find: "a", replace: "b" }],
  };
  assert.deepEqual(draftEditsView(payload), {
    draft: 12,
    title: "Reply",
    revision: 3,
    edits: [
      { find: "failed to pay", replace: "did not pay", reason: "Plainer." },
      { find: "a", replace: "b", reason: "" },
    ],
  });
  assert.equal(draftEditsView({ ...payload, draft_title: "" })?.title, "Draft 12");
  assert.equal(draftEditsView({ ...payload, edits: [{ find: "a" }] }), null);
  assert.equal(draftEditsView({ draft: "x", edits: [] }), null);
  assert.equal(draftEditsView(null), null);
});
