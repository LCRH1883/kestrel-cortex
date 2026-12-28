import assert from "node:assert/strict";
import { test } from "node:test";
import { csvEventDate } from "./timelineCsvDate.ts";

test("a mapped date keeps the source precision and leaves ambiguous or impossible dates undated", () => {
  assert.deepEqual(csvEventDate("2024-02-29"), { precision: "day", dateStart: "2024-02-29" });
  assert.deepEqual(csvEventDate("2024-02"), { precision: "month", dateStart: "2024-02-01" });
  assert.deepEqual(csvEventDate(" 1998 "), { precision: "year", dateStart: "1998-01-01" });
  for (const text of ["02/03/24", "2023-02-29", "2024-13", "0000", ""]) {
    assert.deepEqual(csvEventDate(text), { precision: "unknown", dateStart: "" });
  }
});
