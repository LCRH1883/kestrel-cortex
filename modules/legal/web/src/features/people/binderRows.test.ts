import assert from "node:assert/strict";
import { test } from "node:test";
import { chosenRows, keepOrder, moveRow, pageTotal, sections, startOrder, type BinderRow } from "./binderRows.ts";

const row = (key: string, group: string, date: string | null, more: Partial<BinderRow> = {}): BinderRow => ({
  key, label: key, title: key, group, reasons: [], date, precision: "day", pages: 2, url: "", not_for_court: "", cleared: false, problem: "", fix: "", ...more,
});
const GROUPS = { one: "First", two: "Second", three: "Third" };
const rows = [row("a", "one", "2024-05-08"), row("b", "one", null), row("c", "two", "2023-01-01"),
  row("private", "one", "2020-01-01", { not_for_court: "You marked this not for court." }), row("chat", "two", null, { problem: "No pages." })];

test("by group as offered, or by date with undated files last", () => {
  assert.deepEqual(startOrder(rows, "group"), ["a", "b", "c"]);
  assert.deepEqual(startOrder(rows, "date"), ["c", "a", "b"]);
});

test("sections leave out empty groups and end with what is left out", () => {
  const shown = sections(rows, ["a", "b", "c"], "group", GROUPS);
  assert.deepEqual(shown.map((s) => [s.key, s.rows.map((r) => r.key)]),
    [["one", ["a", "b"]], ["two", ["c"]], ["kept-out", ["private"]], ["problem", ["chat"]]]);
});

test("a file moves inside its own section and stops at the ends", () => {
  const section = sections(rows, ["a", "c", "b"], "group", GROUPS)[0].rows;
  assert.deepEqual(moveRow(["a", "c", "b"], section, "b", -1), ["b", "c", "a"]);
  assert.deepEqual(moveRow(["a", "c", "b"], section, "a", -1), ["a", "c", "b"]);
});

test("a list read again keeps the order made by hand", () => {
  assert.deepEqual(keepOrder(["c", "gone", "a"], ["a", "new", "c"]), ["c", "a", "new"]);
});

test("what is ticked goes in as shown, never a file that can't", () => {
  const chosen = chosenRows(sections(rows, ["b", "a", "c"], "group", GROUPS), () => true);
  assert.deepEqual(chosen.map((r) => r.key), ["b", "a", "c", "private"]);
  assert.equal(pageTotal(chosen), 8);
});
