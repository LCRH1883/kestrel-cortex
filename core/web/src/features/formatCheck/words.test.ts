import assert from "node:assert/strict";
import { test } from "node:test";
import { placeWords, reportText, reportWords, type FormatReport } from "./words.ts";

const base: FormatReport = {
  version: 1, layout: "csv", unit: "rows", problem: "", total: 5, read: 3, skipped: 2,
  skipped_rows: [{ reason: "heading", count: 1, places: [{ row: 1 }] }, { reason: "no_date_or_amount", count: 1, places: [{ row: 5 }] }],
  not_understood: [{ field: "date", reason: "two_digit_year", count: 2, places: [{ row: 2 }, { row: 3 }] }],
  columns: ["date", "posting_date", "other"], date_order: "dmy", notes: ["date_order_from_file"],
};

test("skipped rows are always listed, with their reason and row", () => {
  const words = reportWords(base);
  assert.equal(words.summary, "3 of 5 rows read, 2 skipped");
  assert.deepEqual(words.skipped.map((l) => [l.label, l.where]), [["Heading row", "row 1"], ["No date or no amount", "row 5"]]);
  assert.equal(words.unclear[0].label, "Date: the year has only two digits");
  assert.match(words.notes[0], /day, month, year/);
});

test("places name pages and sheets and say how many are not shown", () => {
  assert.equal(placeWords([{ page: 2, row: 4 }], 1, "rows"), "page 2 row 4");
  assert.equal(placeWords([{ sheet: 1, row: 4 }], 1, "rows"), "sheet 1 row 4");
  assert.equal(placeWords([{ row: 4 }, { row: 9 }], 60, "lines"), "lines 4, 9 and 58 more");
  assert.equal(placeWords([], 60, "lines"), "");
});

test("the text to share uses fixed words even for a code it does not know", () => {
  const text = reportText({ ...base, layout: "Quillfern", problem: "Quillfern",
    skipped_rows: [{ reason: "Quillfern", count: 1, places: [] }],
    not_understood: [{ field: "Quillfern", reason: "Quillfern", count: 1, places: [] }], notes: ["Quillfern"] });
  assert.doesNotMatch(text, /Quillfern/);
  assert.match(reportText(base), /^Format check: CSV statement\n3 of 5 rows read, 2 skipped\nColumns: date, posting date, other/);
});
