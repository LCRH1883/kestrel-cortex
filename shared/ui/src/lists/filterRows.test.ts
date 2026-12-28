import test from "node:test";
import assert from "node:assert/strict";
import { cleanRows, matches, passes, pillText, setRow, type FilterField } from "./filterRows.ts";

const fields: FilterField[] = [
  { key: "issue", label: "Issue", options: [{ value: "A2", label: "A2 Late delivery" }, { value: "A3", label: "A3 Loss" }] },
  { key: "notes", label: "Notes", ops: ["empty", "not_empty"] },
];

test("each operator", () => {
  assert.ok(matches(["A2", "A3"], { field: "issue", op: "any", values: ["a3"] }));
  assert.ok(!matches(["A2"], { field: "issue", op: "all", values: ["A2", "A3"] }));
  assert.ok(matches(["A2", "A3"], { field: "issue", op: "all", values: ["A2", "A3"] }));
  assert.ok(matches(["A1"], { field: "issue", op: "none", values: ["A2"] }));
  assert.ok(matches([], { field: "notes", op: "empty" }));
  assert.ok(matches(["x"], { field: "notes", op: "not_empty" }));
});

test("rows combine; an unfinished row is ignored", () => {
  const values = (f: string) => (f === "issue" ? ["A2"] : []);
  assert.ok(passes(values, [{ field: "issue", op: "any", values: ["A2"] }, { field: "notes", op: "empty" }]));
  assert.ok(!passes(values, [{ field: "notes", op: "not_empty" }]));
  assert.ok(passes(values, [{ field: "issue", op: "any", values: [] }]));
});

test("pill words and cleaning", () => {
  assert.equal(pillText({ field: "issue", op: "any", values: ["A2", "A3"] }, fields), "Issue: any of A2 Late delivery, A3 Loss");
  assert.equal(pillText({ field: "notes", op: "empty" }, fields), "Notes: is empty");
  assert.deepEqual(cleanRows([{ field: "issue", op: "any", values: ["A2", "A2"] }, { field: "issue", op: "all", values: [] },
    { field: "notes", op: "empty", values: ["stray"] }]),
  [{ field: "issue", op: "any", values: ["A2"] }, { field: "notes", op: "empty" }]);
  const rows = setRow([], 0, { field: "issue", op: "any", values: ["A2"] });
  assert.equal(rows.length, 1);
  assert.deepEqual(setRow(rows, 0, null), []);
});
