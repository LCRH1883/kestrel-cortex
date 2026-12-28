import assert from "node:assert/strict";
import { test } from "node:test";
import type { CiteSearchRow } from "./citeApi.ts";
import { readParagraphs, savedPinpoint } from "./paragraphBox.ts";

test("the box takes one paragraph or a range, however the dash is typed", () => {
  assert.deepEqual(readParagraphs(" 15 "), { start: "15", end: "" });
  assert.deepEqual(readParagraphs("15-17"), { start: "15", end: "17" });
  assert.deepEqual(readParagraphs("paras 15 – 17"), { start: "15", end: "17" });
  assert.deepEqual(readParagraphs("15-15"), { start: "15", end: "" });
  assert.deepEqual(readParagraphs("15A"), { start: "15A", end: "" });
  assert.equal(readParagraphs(""), undefined);
  for (const bad of ["17-15", "15, 17", "fifteen", "15-", "<b>"]) assert.equal(readParagraphs(bad), null, bad);
});

test("a saved pinpoint is used only for exactly the same paragraphs of the same case", () => {
  const row = (pinpoint_id: number, pin_kind: "para" | "page", pin_start: string, pin_end = "", authority_id = 1): CiteSearchRow =>
    ({ kind: "case", authority_id, pinpoint_id, label: "x", pin_kind, pin_start, pin_end });
  const rows = [row(1, "page", "15"), row(2, "para", "15", "", 9), row(3, "para", "15", "17"), row(4, "para", "15", "15")];
  assert.equal(savedPinpoint(rows, 1, { start: "15", end: "" })?.pinpoint_id, 4);
  assert.equal(savedPinpoint(rows, 1, { start: "15", end: "17" })?.pinpoint_id, 3);
  assert.equal(savedPinpoint(rows, 1, { start: "16", end: "" }), undefined);
});
