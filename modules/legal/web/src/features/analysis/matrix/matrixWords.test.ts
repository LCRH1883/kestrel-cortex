import assert from "node:assert/strict";
import { test } from "node:test";
import { columnsThatFit, countLine, rowGaps, says } from "./matrixWords.ts";

test("a row's gaps are short, and leave out what another column says", () => {
  const gaps = [
    { code: "no_support", message: "No supporting source recorded (a coverage gap, not proof it is false)" },
    { code: "unreviewed", message: "Proposition not yet reviewed" },
    { code: "new_rule", message: "Something the server added" },
  ];
  assert.deepEqual(rowGaps(gaps).map((g) => g.word), ["No source yet", "Something the server added"]);
});

test("uses are counted apart from their originals and origins", () => {
  assert.equal(countLine({ uses: 3, distinct_sources: 2, origins: 1 }), "3 uses · 2 originals · 1 origin");
  assert.equal(countLine({ uses: 1, distinct_sources: 1 }), "1 use · 1 original");
});

test("a party's stance reads as a sentence", () => {
  assert.equal(`Northgate ${says("denies")}`, "Northgate denies");
});

test("supports and contradicts always stay; the others step aside as the matrix narrows", () => {
  assert.equal(columnsThatFit(0).size, 6);
  assert.equal(columnsThatFit(684).size, 6);
  assert.deepEqual([...columnsThatFit(500)], ["supports", "contradicts", "says"]);
  assert.deepEqual([...columnsThatFit(300)], ["supports", "contradicts"]);
});
