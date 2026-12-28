import assert from "node:assert/strict";
import test from "node:test";
import {
  buildRequest,
  cleanFilters,
  countLine,
  DEFAULT_OPTIONS,
  fileBadges,
  isReportKind,
  omittedLine,
  activeViewTab,
  viewTabs,
} from "./reportsApi.ts";

test("empty filters are dropped and text is trimmed", () => {
  assert.deepEqual(cleanFilters({ claim: "", text: "  crane ", tags: [], date_from: "2024-03-01" }), {
    text: "crane",
    date_from: "2024-03-01",
  });
});

test("shareable reports never ask for notes, not even as a column", () => {
  const req = buildRequest("events_spreadsheet", "shareable", {}, {
    ...DEFAULT_OPTIONS,
    include_notes: true,
    columns: ["date", "event", "notes"],
  });
  assert.equal(req.options.include_notes, false);
  assert.deepEqual(req.options.columns, ["date", "event"]);
  assert.deepEqual(req.formats, ["xlsx"]);
});

test("formats are kept to those the report makes; columns only for tables", () => {
  const req = buildRequest("chronology_table", "private", {}, DEFAULT_OPTIONS, ["pdf", "xlsx"]);
  assert.deepEqual(req.formats, ["pdf"]);
  assert.deepEqual(req.options.columns, ["date", "event", "issues", "sources"]);
  const doc = buildRequest("events_by_issue", "private", {}, { ...DEFAULT_OPTIONS, columns: ["date"], header_line: " Draft " });
  assert.equal(doc.options.columns, undefined);
  assert.equal(doc.options.header_line, "Draft");
  assert.deepEqual(doc.formats, ["docx"]);
});

test("plain words for counts and omissions", () => {
  assert.equal(omittedLine(0), "Nothing is left out for this audience.");
  assert.equal(omittedLine(1), "Shareable leaves out 1 “not for court” item.");
  assert.equal(omittedLine(2), "Shareable leaves out 2 “not for court” items.");
  assert.equal(countLine({ row_count: 18, undated_left_out: 9 }), "18 events · 9 undated left out");
  assert.equal(countLine({ row_count: 1, undated_left_out: 0 }), "1 event");
});

test("report kinds and file badges", () => {
  assert.equal(isReportKind("exhibit_list"), true);
  assert.equal(isReportKind("chronology"), false);
  assert.equal(isReportKind("places_and_things"), true);
  assert.deepEqual(buildRequest("transcript_excerpts", "private", {}, DEFAULT_OPTIONS).formats, ["docx", "xlsx"]);
  assert.deepEqual(fileBadges([{ name: "a.docx" }, { name: "a.xlsx" }, { name: "a-pack.zip" }]), ["DOCX", "XLSX", "ZIP"]);
});

test("view tabs: All events first, then saved views with the grid's counts", () => {
  const views = [{ id: 7, name: "Crane issues", starred: true }, { id: 9, name: "Disputed" }];
  assert.deepEqual(viewTabs(views, { 7: 2, 9: 0 }, 23), [
    { key: "all", label: "All events", count: 23 },
    { key: "7", label: "Crane issues", count: 2, starred: true },
    { key: "9", label: "Disputed", count: 0, starred: undefined },
  ]);
  assert.equal(viewTabs(views, undefined, undefined)[1].count, undefined);
});

test("the open tab falls back to All events when the view is gone", () => {
  assert.equal(activeViewTab(undefined, []), "all");
  assert.equal(activeViewTab(7, [{ id: 7 }]), "7");
  assert.equal(activeViewTab(7, undefined), "7");
  assert.equal(activeViewTab(8, [{ id: 7 }]), "all");
});
