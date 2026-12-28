// Run: node --test core/web/src/features/chats/timeline/densityAxis.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { BREAK_UNITS, buildAxis, dayAt, yOf } from "./densityAxis.ts";

const d = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

describe("day strip axis", () => {
  it("keeps one unit per day when there is no long empty stretch", () => {
    const axis = buildAxis([d("2024-01-01"), d("2024-01-10"), d("2024-01-31")]);
    assert.equal(axis.parts.length, 1);
    assert.equal(axis.units, 31);
    assert.equal(yOf(axis, d("2024-01-10")), 9);
    assert.equal(dayAt(axis, 9.5), d("2024-01-10"));
  });

  it("folds a stray old date into a short break", () => {
    const axis = buildAxis([d("1998-09-14"), d("2022-09-01"), d("2022-09-02")]);
    assert.deepEqual(axis.parts.map(p => [p.kind, p.units]), [["days", 1], ["break", BREAK_UNITS], ["days", 2]]);
    assert.equal(axis.units, 1 + BREAK_UNITS + 2);
    assert.equal(yOf(axis, d("2022-09-02")), 1 + BREAK_UNITS + 1);
    // A click in the break goes to the first day after it.
    assert.equal(dayAt(axis, 2), d("2022-09-01"));
    // A day in the break (the view between) sits inside it.
    const mid = yOf(axis, d("2010-09-01"));
    assert.ok(mid > 1 && mid < 1 + BREAK_UNITS);
  });

  it("keeps a break visible beside many days", () => {
    const days = [d("1998-09-14")];
    for (let i = 0; i < 900; i++) days.push(d("2022-09-01") + i * 86400000);
    const axis = buildAxis(days);
    assert.equal(axis.parts[1].units, 27);
    assert.equal(axis.units, 1 + 27 + 900);
  });
});
