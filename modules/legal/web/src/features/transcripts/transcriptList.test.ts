// Run: node --test modules/legal/web/src/features/transcripts/transcriptList.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  excerptSplit, excerptTotal, filterTranscripts, transcriptFacets, transcriptView, viewCounts, type ListedTranscript,
} from "./transcriptList.ts";

const row = (id: number, over: Partial<ListedTranscript> = {}): ListedTranscript => ({
  id, label: `TR-${id}`, title: `Examination ${id}`, evidence_label: `EV-${id}`, witness: null, taken_on: null,
  unexplained: 0, ...over,
});
const ROWS = [
  row(1, { witness: { id: 7, name: "Wren Example" }, taken_on: "2024-03-02" }),
  row(2, { witness: { id: 8, name: "Ash Sample" }, taken_on: "2023-11-20", unexplained: 3 }),
  row(3, { taken_on: "2024-06-01", unexplained: 1 }),
];
const none = { view: "all" as const, q: "", witness: "", year: "" };

describe("transcript list", () => {
  it("counts every tab over the whole case", () => {
    assert.deepEqual(viewCounts(ROWS), { all: 3, check: 2, no_witness: 1 });
  });

  it("reads an unknown view as All", () => {
    assert.equal(transcriptView("check"), "check");
    assert.equal(transcriptView("nonsense"), "all");
    assert.equal(transcriptView(null), "all");
  });

  it("filters by view, witness, year and search together", () => {
    const ids = (f: Partial<typeof none>) => filterTranscripts(ROWS, { ...none, ...f }).map((t) => t.id);
    assert.deepEqual(ids({ view: "check" }), [2, 3]);
    assert.deepEqual(ids({ witness: "none" }), [3]);
    assert.deepEqual(ids({ witness: "7" }), [1]);
    assert.deepEqual(ids({ year: "2024" }), [1, 3]);
    assert.deepEqual(ids({ q: "ash" }), [2]);
    assert.deepEqual(ids({ view: "check", year: "2024" }), [3]);
  });

  it("offers witnesses by name, no witness last, and years newest first, with counts", () => {
    const f = transcriptFacets(ROWS);
    assert.deepEqual(f.witness, [
      { value: "8", label: "Ash Sample", count: 1 },
      { value: "7", label: "Wren Example", count: 1 },
      { value: "none", label: "No witness named", count: 1 },
    ]);
    assert.deepEqual(f.year, [{ value: "2024", label: "2024", count: 2 }, { value: "2023", label: "2023", count: 1 }]);
  });
});

describe("excerpts for court in the list", () => {
  const counts = { 1: { ours: 5, theirs: 1 }, 3: { ours: 2, theirs: 0 } };

  it("adds both sides up and says whose they are only when the other side has some", () => {
    assert.deepEqual([1, 2, 3].map((id) => excerptTotal(counts, id)), [6, 0, 2]);
    assert.deepEqual([1, 2, 3].map((id) => excerptSplit(counts, id)), ["5 ours, 1 theirs", "", ""]);
  });

  it("filters by having excerpts or none yet, and leaves every row in until they are counted", () => {
    const ids = (excerpts: string, c?: typeof counts) => filterTranscripts(ROWS, { ...none, excerpts }, c).map((t) => t.id);
    assert.deepEqual(ids("has", counts), [1, 3]);
    assert.deepEqual(ids("none", counts), [2]);
    assert.deepEqual(ids("has"), [1, 2, 3]);
  });

  it("offers the filter with counts once they are known", () => {
    assert.deepEqual(transcriptFacets(ROWS, counts).excerpts, [
      { value: "has", label: "Has excerpts", count: 2 }, { value: "none", label: "None yet", count: 1 },
    ]);
    assert.deepEqual(transcriptFacets(ROWS).excerpts, []);
  });
});
