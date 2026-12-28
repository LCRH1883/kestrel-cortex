import assert from "node:assert/strict";
import { test } from "node:test";
import { transcriptLines } from "./transcriptHref.ts";

test("a transcript passage opens its transcript at its lines", () => {
  const at = transcriptLines("C1", { locator: { kind: "transcript", transcript_id: 7, label: "TR-0002", range: "14:3–14:9", page: 2, page_end: 2 } });
  assert.equal(at?.where, "TR-0002 14:3–14:9");
  const url = new URL(at!.href, "http://x");
  assert.equal(url.pathname, "/c/C1/transcripts");
  assert.deepEqual([url.searchParams.get("t"), url.searchParams.get("at")], ["7", "14:3–14:9"]);
});

test("other passages stay in the reader", () => {
  assert.equal(transcriptLines("C1", undefined), null);
  assert.equal(transcriptLines("C1", { locator: { kind: "pdf_page", page: 2, page_end: 2, copy: "original", rendition: null } }), null);
});
