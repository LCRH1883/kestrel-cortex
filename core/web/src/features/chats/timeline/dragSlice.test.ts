// Run: node --test core/web/src/features/chats/timeline/dragSlice.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { dragRange, edgeScroll, limitWords, MAX_SLICE_MS, rowTimesAt, tooLong, type RowSpan } from "./dragSlice.ts";

const T = Date.parse("2026-03-03T09:00:00Z");
const MIN = 60_000;
/** A page of rows, 40 px each: a day divider, three message rows, a silence divider, one more message row. */
const SPANS: RowSpan[] = [
  { start: 36, end: 76, first: null, last: null },
  { start: 76, end: 116, first: T, last: T + 20_000 },
  { start: 116, end: 156, first: T + MIN, last: T + MIN },
  { start: 156, end: 196, first: T + 5 * MIN, last: T + 5 * MIN + 30_000 },
  { start: 196, end: 236, first: null, last: null },
  { start: 236, end: 276, first: T + 600 * MIN, last: T + 601 * MIN },
];

describe("rowTimesAt", () => {
  it("gives the times of the row under the pointer", () => {
    assert.deepEqual(rowTimesAt(SPANS, 80), { first: T, last: T + 20_000 });
    assert.deepEqual(rowTimesAt(SPANS, 155.5), { first: T + MIN, last: T + MIN });
    assert.deepEqual(rowTimesAt(SPANS, 156), { first: T + 5 * MIN, last: T + 5 * MIN + 30_000 });
  });

  it("takes the nearest row above the first and below the last", () => {
    assert.deepEqual(rowTimesAt(SPANS, -500, -1), { first: T, last: T + 20_000 });
    assert.deepEqual(rowTimesAt(SPANS, 9999), { first: T + 600 * MIN, last: T + 601 * MIN });
  });

  it("on a divider, stops at the last row passed in the direction of the drag", () => {
    // Going down onto the silence divider: the row below it is not reached yet.
    assert.deepEqual(rowTimesAt(SPANS, 200, 1), { first: T + 5 * MIN, last: T + 5 * MIN + 30_000 });
    // Going up onto it: the row above is not reached yet.
    assert.deepEqual(rowTimesAt(SPANS, 200, -1), { first: T + 600 * MIN, last: T + 601 * MIN });
    // The day divider at the top has no row above it: the row below, either way.
    assert.deepEqual(rowTimesAt(SPANS, 40, 1), { first: T, last: T + 20_000 });
    assert.deepEqual(rowTimesAt(SPANS, 40, -1), { first: T, last: T + 20_000 });
  });

  it("is null when nothing on the page has a time", () => {
    assert.equal(rowTimesAt([], 10), null);
    assert.equal(rowTimesAt([SPANS[0], SPANS[4]], 50), null);
  });
});

describe("dragRange", () => {
  const at = (y: number, toward: 1 | -1 = 1) => rowTimesAt(SPANS, y, toward)!;

  it("runs from the first instant of the top row to the last instant of the bottom row", () => {
    assert.deepEqual(dragRange(at(80), at(170)), { start: T, end: T + 5 * MIN + 30_000 });
  });

  it("is the same slice dragged upwards", () => {
    assert.deepEqual(dragRange(at(170), at(80, -1)), dragRange(at(80), at(170)));
  });

  it("covers one whole row when the drag stays inside it", () => {
    assert.deepEqual(dragRange(at(240), at(270)), { start: T + 600 * MIN, end: T + 601 * MIN });
  });

  it("keeps the times of the row pressed after that row has scrolled off the page", () => {
    const anchor = at(80);
    // Later rows only: the page was scrolled down while dragging, and the pressed row is no longer laid out.
    const later: RowSpan[] = [{ start: 4000, end: 4040, first: T + 3 * 86_400_000, last: T + 3 * 86_400_000 + MIN }];
    assert.deepEqual(dragRange(anchor, rowTimesAt(later, 4010)!), { start: T, end: T + 3 * 86_400_000 + MIN });
  });
});

describe("the 31-day limit", () => {
  it("allows exactly 31 days and refuses more, in words", () => {
    assert.equal(tooLong({ start: T, end: T + MAX_SLICE_MS }), false);
    assert.equal(limitWords({ start: T, end: T + MAX_SLICE_MS }), "");
    assert.equal(tooLong({ start: T, end: T + MAX_SLICE_MS + 1 }), true);
    assert.equal(
      limitWords({ start: T, end: T + 40 * 86_400_000 - 5 }),
      "This is 40 days. An excerpt holds at most 31 days: choose a shorter slice.",
    );
  });
});

describe("edgeScroll", () => {
  it("does nothing away from the edges", () => {
    assert.equal(edgeScroll(300, 100, 700), 0);
    assert.equal(edgeScroll(148, 100, 700), 0);
    assert.equal(edgeScroll(652, 100, 700), 0);
  });

  it("scrolls up near the top and down near the bottom, faster closer to the edge", () => {
    assert.ok(edgeScroll(140, 100, 700) < 0 && edgeScroll(110, 100, 700) < edgeScroll(140, 100, 700));
    assert.ok(edgeScroll(660, 100, 700) > 0 && edgeScroll(690, 100, 700) > edgeScroll(660, 100, 700));
  });

  it("is capped when the pointer is past the edge, and off in an area too short to have a middle", () => {
    assert.equal(edgeScroll(-400, 100, 700), -28);
    assert.equal(edgeScroll(5000, 100, 700), 28);
    assert.equal(edgeScroll(120, 100, 180), 0);
  });
});
