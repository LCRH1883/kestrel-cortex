import assert from "node:assert/strict";
import { test } from "node:test";
import { fitColumns } from "./fitColumns.ts";

const columns = [
  { key: "file", width: 150, from: 480 }, { key: "registry", width: 130, from: 860 }, { key: "stage", width: 140 },
  { key: "status", width: 120, from: 720 }, { key: "claims", width: 80, from: 600 },
];
const keys = (width: number) => fitColumns(columns, width, 48).map((c) => c.key);

test("everything shows when there is room", () => {
  assert.deepEqual(keys(1200), ["file", "registry", "stage", "status", "claims"]);
});

test("the least used column goes first when the name would be squeezed", () => {
  assert.deepEqual(keys(864), ["file", "stage", "status", "claims"]);
});

test("a column with no limit of its own always stays", () => {
  assert.deepEqual(keys(300), ["stage"]);
});
