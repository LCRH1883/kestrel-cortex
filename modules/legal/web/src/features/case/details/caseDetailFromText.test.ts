import assert from "node:assert/strict";
import { test } from "node:test";
import { detailProblem, detailValue, oneLine } from "./caseDetailFromText.ts";

test("oneLine joins a title selected across lines of the page", () => {
  assert.equal(oneLine("  Alder Homes Ltd.\n   v.\nBirch  Supply Inc. "), "Alder Homes Ltd. v. Birch Supply Inc.");
});

test("detailProblem refuses an empty or over-long selection", () => {
  assert.equal(detailProblem("court_file_number", ""), "Select some text first.");
  assert.match(detailProblem("court_file_number", "S".repeat(61)) ?? "", /at most 60 characters; the selection has 61/);
  assert.equal(detailProblem("title", "Alder Homes Ltd. v. Birch Supply Inc."), null);
});

test("detailValue drops the label printed before a court file number", () => {
  assert.equal(detailValue("court_file_number", "No. S-123456"), "S-123456");
  assert.equal(detailValue("court_file_number", "Court File No.: VLC-S-S-241234"), "VLC-S-S-241234");
  assert.equal(detailValue("court_file_number", "S-123456"), "S-123456");
  assert.equal(detailValue("court_file_number", "No."), "No.");
  assert.equal(detailValue("court_file_number", "NO-123"), "NO-123");
  assert.equal(detailValue("title", "No. 5 Road Holdings Ltd. v. Birch"), "No. 5 Road Holdings Ltd. v. Birch");
});
