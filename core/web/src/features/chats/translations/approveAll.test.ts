// Run: node --test core/web/src/features/chats/translations/approveAll.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { approveAllButton, approveAllCounts, approveAllNote, approveAllQuestion, approvedWords } from "./approveAll.ts";

describe("approve all", () => {
  it("covers messages and transcripts to review, less transcript translations of an earlier text", () => {
    const c = approveAllCounts({ counts: { candidate: 12 }, transcripts: { to_review: 3, outdated: 1 } });
    assert.deepEqual(c, { messages: 12, transcripts: 2, outdated: 1 });
    assert.equal(approveAllButton(c), "Approve all 14 to review");
    assert.equal(approveAllQuestion(c), "Approve the translations of 12 messages and 2 voice-note transcripts?");
    assert.match(approveAllNote(c), /logged under your name\. 1 transcript translation made from an earlier text of its transcript is left/);
  });
  it("says one and none in words", () => {
    const c = approveAllCounts({ counts: { candidate: 1 }, transcripts: { to_review: 0 } });
    assert.deepEqual(c, { messages: 1, transcripts: 0, outdated: 0 });
    assert.equal(approveAllQuestion(c), "Approve the translations of 1 message and 0 voice-note transcripts?");
    assert.equal(approveAllNote(c), "Each one is marked approved as it stands and the approval is logged under your name.");
    assert.equal(approveAllQuestion({ messages: 0, transcripts: 1, outdated: 0 }), "Approve the translations of 0 messages and 1 voice-note transcript?");
    assert.match(approveAllNote({ messages: 0, transcripts: 0, outdated: 2 }), /2 transcript translations made from an earlier text of their transcript are left/);
  });
  it("works for a layer without transcript counts", () => {
    assert.deepEqual(approveAllCounts({ counts: { candidate: 4 } }), { messages: 4, transcripts: 0, outdated: 0 });
    assert.deepEqual(approveAllCounts({ counts: { candidate: 0 }, transcripts: { to_review: 1, outdated: 5 } }), { messages: 0, transcripts: 0, outdated: 5 });
  });
  it("reports what was done from the server's counts", () => {
    assert.equal(approvedWords({ messages: 1200, transcripts: 1 }), "Approved: the translations of 1,200 messages and 1 voice-note transcript.");
  });
});
