import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { atMessage, moveLines } from "./originalLines.ts";

describe("show in original", () => {
  it("opens on the message, expanding a small excerpt without losing the opposite end", () => {
    const initial = atMessage(20, 23);
    assert.deepEqual(initial, { from: 16, to: 27, focus: 20 });
    const earlier = moveLines(initial, 100, "earlier");
    assert.deepEqual(earlier, { from: 1, to: 27, focus: 15 });
    assert.equal(moveLines(earlier, 100, "earlier"), earlier);
    assert.deepEqual(moveLines(earlier, 100, "later"), { from: 1, to: 47, focus: 28 });
    const ending = atMessage(97, 99);
    assert.equal(moveLines(ending, 99, "later"), ending);
  });

  it("can read past line 400 and return to the first line of a very long message", () => {
    const first = atMessage(1, 842);
    const middle = moveLines(first, 843, "later");
    const end = moveLines(middle, 843, "later");
    assert.deepEqual(first, { from: 1, to: 400, focus: 1 });
    assert.deepEqual(middle, { from: 381, to: 780, focus: 401 });
    assert.equal(end.to, 843);
    assert.equal(end.focus, 781);
    assert.equal(moveLines(end, 843, "later"), end);
    assert.equal(moveLines(moveLines(end, 843, "earlier"), 843, "earlier").from, 1);
  });

  it("never skips a line, stalls or exceeds the server limit, even at a partial page", () => {
    for (const count of [1, 19, 400, 401, 801, 20_000]) {
      for (const length of [1, 390, 391, 399, 400, 811]) {
        let part = atMessage(1, Math.min(count, length));
        for (const way of ["later", "earlier"] as const) {
          while (way === "later" ? part.to < count : part.from > 1) {
            const next = moveLines(part, count, way);
            assert.ok(next.from >= 1 && next.to <= count && next.to - next.from < 400);
            assert.ok(next.from <= next.focus && next.focus <= next.to);
            assert.equal(next.focus, way === "later" ? part.to + 1 : part.from - 1);
            part = next;
          }
        }
      }
    }
  });
});
