import test from "node:test";
import assert from "node:assert/strict";
import { defaultView, listRows, treeRows } from "./order.ts";

const rows = [{ name: "Doc 10", date: "2026-03-01" }, { name: "Doc 2", date: null }, { name: "Doc 5", date: "2026-04-02" }];
const fields = { Name: (r: typeof rows[number]) => r.name, Date: (r: typeof rows[number]) => r.date };
test("natural ordering, missing dates last, reset preserves source order", () => {
  assert.deepEqual(listRows(rows, fields, { ...defaultView, sort: "Name" }), [rows[1], rows[2], rows[0]]);
  assert.deepEqual(listRows(rows, fields, { ...defaultView, sort: "Date", descending: true }), [rows[2], rows[0], rows[1]]);
  assert.equal(listRows(rows, fields, defaultView), rows);
  assert.equal(rows[0].name, "Doc 10");
});
test("filters combine across fields and ignore case and outer whitespace", () => {
  assert.deepEqual(listRows(rows, fields, { ...defaultView, filters: { Name: " DOC ", Date: "04-" } }), [rows[2]]);
});

test("search combines words across named fields and respects column filters", () => {
  const view = { ...defaultView, query: " 2026   DOC ", filters: { Name: "5" } };
  assert.deepEqual(listRows(rows, fields, view), [rows[2]]);
  assert.deepEqual(listRows([{ ...rows[0], hidden: "private" }], fields, { ...defaultView, query: "private" }), []);
});

test("tree filters keep matching descendants with their parents and sort siblings only", () => {
  type Item = { name: string; children?: Item[] };
  const tree: Item[] = [{ name: "Group", children: [{ name: "Note 3" }, { name: "Other" }, { name: "Note 1" }] }, { name: "Empty" }];
  const result = treeRows<Item>(tree, { Name: r => r.name }, { ...defaultView, query: "note", sort: "Name" });
  assert.deepEqual(result, [{ name: "Group", children: [{ name: "Note 1" }, { name: "Note 3" }] }]);
  assert.equal(tree[0].children?.length, 3);
});

test("numeric fields sort signed and fractional values by magnitude with blanks last", () => {
  const values = [-2, 1.2, -10, 1.15, null, 0];
  const fields = { Value: (v: number | null) => v };
  assert.deepEqual(listRows(values, fields, { ...defaultView, sort: "Value" }), [-10, -2, 0, 1.15, 1.2, null]);
  assert.deepEqual(listRows(values, fields, { ...defaultView, sort: "Value", descending: true }), [1.2, 1.15, 0, -2, -10, null]);
});
