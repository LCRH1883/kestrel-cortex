import assert from "node:assert/strict";
import test from "node:test";
import { byTranscript, transcriptLineUrl, type TestimonyLine } from "./testimony.ts";

const line = (transcript_id: number, page: number, n: number): TestimonyLine => ({
  transcript_id, label: `TR-000${transcript_id}`, title: "Discovery", taken_on: null, witness: "", page, line: n,
  speaker: "A", text: "the pier", name: "the pier",
});

test("each line opens its transcript at page:line", () => {
  assert.equal(transcriptLineUrl("C1", line(3, 45, 12)), "/c/C1/transcripts?t=3&at=45%3A12");
});

test("lines are grouped by transcript in the order they came", () => {
  const groups = byTranscript([line(1, 4, 2), line(2, 1, 1), line(1, 9, 3)]);
  assert.deepEqual(groups.map((g) => [g.label, g.lines.map((l) => `${l.page}:${l.line}`)]),
    [["TR-0001", ["4:2", "9:3"]], ["TR-0002", ["1:1"]]]);
});
