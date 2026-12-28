// Run: node --test modules/legal/web/src/features/transcripts/transcriptView.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  barsByLine, cite, find, indexOf, parseRange, rangeLabel, selection, speakerCounts, speakerWord, turnSpeakers,
  type LineRow,
} from "./transcriptView.ts";

const LINES: LineRow[] = [
  [45, 1, "Q", "Q.  You spoke with Ms. Lin that week?"],
  [45, 2, "A", "A.  I did, by telephone."],
  [45, 3, "Q", "Q.  What did you tell her?"],
  [45, 4, "A", "A.  I said they would be delivered within the"],
  [45, 5, "", "week."],
  [46, 1, "MR. OKAFOR", "MR. OKAFOR:  Objection."],
  [46, 2, "A", "A.  The gate log, Exhibit 4."],
];

describe("page:line references", () => {
  it("reads ranges the way people write them", () => {
    assert.deepEqual(parseRange("45:12–46:3"), [[45, 12], [46, 3]]);
    assert.deepEqual(parseRange("45:12-16"), [[45, 12], [45, 16]]);
    assert.deepEqual(parseRange("45:12"), [[45, 12], [45, 12]]);
    assert.equal(parseRange("46:1-45:2"), null);
    assert.equal(parseRange("page 45"), null);
    assert.equal(rangeLabel([45, 12], [46, 3]), "45:12–46:3");
    assert.equal(cite("TR-0003", [45, 12], [46, 3]), "TR-0003 45:12–46:3");
  });
  it("finds the line at or after a reference", () => {
    assert.equal(indexOf(LINES, [45, 4]), 3);
    assert.equal(indexOf(LINES, [45, 9]), 5);
    assert.equal(indexOf(LINES, [47, 1]), -1);
  });
});

describe("speakers", () => {
  it("carries a turn onto lines without a marker", () => {
    assert.deepEqual(turnSpeakers(LINES), ["Q", "A", "Q", "A", "A", "MR. OKAFOR", "A"]);
    assert.deepEqual(speakerCounts(LINES), [
      { speaker: "Q", count: 2 }, { speaker: "A", count: 4 }, { speaker: "MR. OKAFOR", count: 1 },
    ]);
    assert.equal(speakerWord("Q"), "Questions (Q)");
    assert.equal(speakerWord("MR. OKAFOR"), "Mr. Okafor");
  });
});

describe("find and bars", () => {
  it("finds lines with every word", () => {
    assert.deepEqual(find(LINES, "exhibit gate"), [6]);
    assert.deepEqual(find(LINES, "  "), []);
  });
  it("puts ours before theirs on shared lines", () => {
    const bars = barsByLine(LINES, [
      { id: 2, from: [45, 4], to: [46, 1], side: "theirs" },
      { id: 1, from: [45, 3], to: [45, 4], side: "ours" },
    ]);
    assert.deepEqual(bars.get(3)?.map((b) => b.id), [1, 2]);
    assert.deepEqual(bars.get(5)?.map((b) => b.id), [2]);
    assert.equal(bars.get(6), undefined);
  });
  it("turns two clicks into a range in reading order", () => {
    assert.deepEqual(selection(LINES, 5, 2), [[45, 3], [46, 1]]);
    assert.equal(selection(LINES, 0, 99), null);
  });
});
