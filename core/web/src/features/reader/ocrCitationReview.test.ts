import assert from "node:assert/strict";
import test from "node:test";
import { formatUsageCounts, mapTextareaOffset, movedPageNotice, reviewReason, waitingWords } from "./ocrCitationReviewLogic.ts";

test("formatUsageCounts formats singular, plural, zero-filtered, and unknown keys", () => {
  assert.equal(
    formatUsageCounts({ comments: 1, evidence_uses: 2, event_accounts: 1, tags: 0 }),
    "1 comment, 2 evidence links, 1 timeline account",
  );
  assert.equal(
    formatUsageCounts({ frozen_binders: 1, draft_links: 3, custom_ref: 2 }),
    "1 frozen binder, 3 saved notes, 2 custom ref",
  );
  assert.equal(formatUsageCounts({}), "");
});

test("mapTextareaOffset restores UTF-16 offsets across CRLF and Unicode characters", () => {
  const stored = "첫 줄\r\nSecond line\r\nReceipt 0049 🎉";
  const normalized = stored.replace(/\r\n/g, "\n");
  const start = normalized.indexOf("Receipt 0049 🎉");
  const end = start + "Receipt 0049 🎉".length;
  const mappedStart = mapTextareaOffset(stored, normalized, start);
  const mappedEnd = mapTextareaOffset(stored, normalized, end);
  assert.equal(stored.slice(mappedStart, mappedEnd), "Receipt 0049 🎉");
});

test("movedPageNotice reports cross-page location changes and ignores unchanged pages", () => {
  assert.equal(movedPageNotice(1, 1, [1]), null);
  assert.equal(movedPageNotice(1, null, [1]), null);
  assert.equal(movedPageNotice(1, 1, [2]), "Matching passage moved from page 1 to page 2.");
  assert.equal(movedPageNotice(1, 2, [2, 3]), "Matching passage moved from pages 1–2 to pages 2, 3.");
});

test("reviewReason says why a person is asked", () => {
  const place = { segments: [], text: "x", marks: [], near: false };
  const item = { kind: "text", status: "several_matches" as const, candidates: [place, place], same_area: false, usage_counts: { comments: 1 } };
  assert.match(reviewReason(item), /more than one place\. Choose/);
  assert.match(reviewReason({ ...item, candidates: [place] }), /may be another passage/);
  assert.match(reviewReason({ ...item, status: "text_changed", candidates: [] }), /not found/);
  assert.match(reviewReason({ ...item, status: "text_changed", candidates: [place] }), /most similar text/);
  assert.match(reviewReason({ ...item, status: "exact_match" }), /by itself/);
  assert.match(reviewReason({ ...item, kind: "region", status: "region_or_non_text", same_area: true }), /marked area/);
});

test("waitingWords says the passage is shown as cited", () => {
  assert.match(waitingWords({ why: "new_reading", version: 1 }), /as it was cited, in the earlier text/);
  assert.match(waitingWords({ why: "new_version", version: 3 }), /replaced by version 3/);
});
