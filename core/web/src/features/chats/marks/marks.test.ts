// Run: node --test core/web/src/features/chats/marks/marks.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { markedCount, marksIn, runsLabel, withCourtMarks, type ChatCourtMarks, type CourtMark } from "./marks.ts";

const mark = (id: number, runs: [number, number][]): CourtMark => ({
  id, anchor_id: null, name: "", reason: "", created_by: "sam", created_at: "2026-12-08T10:00:00Z",
  marked_in: { generation: 1, from_seq: runs[0]?.[0] ?? 1, to_seq: runs[0]?.[1] ?? 1, messages: 1 }, runs, found: 1,
});
const data: ChatCourtMarks = {
  generation: 2, label: "Not for court", log: [], seqs: [4, 5, 6, 9],
  marks: [mark(1, [[4, 6]]), mark(2, [[6, 6], [9, 9]]), mark(3, [])],
};

describe("not-for-court marks", () => {
  it("finds the marks that touch a run", () => {
    assert.deepEqual(marksIn(data, { from: 1, to: 3 }), []);
    assert.deepEqual(marksIn(data, { from: 6, to: 7 }).map((m) => m.id), [1, 2]);
    assert.deepEqual(marksIn(data, { from: 9, to: 9 }).map((m) => m.id), [2]);
    assert.deepEqual(marksIn(undefined, { from: 1, to: 9 }), []);
    assert.equal(markedCount(data, { from: 5, to: 9 }), 3);
  });

  it("adds the marks to the per-message markers without touching the notes", () => {
    const base = new Map([[4, { notes: 2, uses: 0, events: 0, tags: ["x"] }]]);
    const out = withCourtMarks(base, data);
    assert.deepEqual(out.get(4), { notes: 2, uses: 0, events: 0, tags: ["x"], court: [1] });
    assert.deepEqual(out.get(6)?.court, [1, 2]);
    assert.equal(out.get(7), undefined);
    assert.deepEqual(base.get(4), { notes: 2, uses: 0, events: 0, tags: ["x"] });
    assert.equal(withCourtMarks(base, undefined), base);
  });

  it("says where a mark is in words", () => {
    assert.equal(runsLabel([[4, 6]]), "messages 4–6");
    assert.equal(runsLabel([[6, 6], [9, 10]]), "message 6, messages 9–10");
    assert.equal(runsLabel([]), "not in this reading");
  });
});
