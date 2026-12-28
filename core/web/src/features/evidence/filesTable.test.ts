import assert from "node:assert/strict";
import test from "node:test";
import {
  bulkChanges, bulkText, documentDate, eventsText, fileColumnWidth, folderTree, inFolder, readHidden, stepAside, tableWidth, TITLE_MIN_WIDTH, TITLE_ROOM, undoRequest,
} from "./filesTable.ts";

test("document dates print at their precision without shifting the day", () => {
  assert.equal(documentDate("2025-03-04", "day"), "4 Mar 2025");
  assert.equal(documentDate("2025-03-01", "month"), "Mar 2025");
  assert.equal(documentDate("2025-01-01", "year"), "2025");
  assert.equal(documentDate(null), "");
  assert.equal(eventsText(1), "1 event");
  assert.equal(eventsText(undefined), "0 events");
});

test("hidden columns survive a broken or old stored value", () => {
  assert.deepEqual(readHidden(null), ["processing", "folder"]);
  assert.deepEqual(readHidden("not json"), ["processing", "folder"]);
  assert.deepEqual(readHidden('["author","gone"]'), ["author"]);
  assert.deepEqual(readHidden("[]"), []);
});

test("the folder tree counts files in each folder and below, loose files last", () => {
  const tree = folderTree(["Bundle.zip/Letters", "Bundle.zip/Letters", "Bundle.zip", "", undefined, "Other.zip/A/B"]);
  assert.deepEqual(tree.map((n) => [n.path, n.depth, n.count]), [
    ["Bundle.zip", 0, 3], ["Bundle.zip/Letters", 1, 2], ["Other.zip", 0, 1], ["Other.zip/A", 1, 1],
    ["Other.zip/A/B", 2, 1], ["", 0, 2],
  ]);
  assert.equal(tree[tree.length - 1].name, "Not in a folder");
  assert.ok(inFolder("Bundle.zip/Letters", "Bundle.zip"));
  assert.ok(!inFolder("Bundle.zipper", "Bundle.zip"));
  assert.ok(inFolder("", ""));
  assert.ok(!inFolder("Bundle.zip", ""));
});

test("bulk details send only filled fields and undo restores what the server reported", () => {
  assert.deepEqual(bulkChanges({ document_type: " Contract ", author: "", recipients: "Ann; Bo" }),
    { document_type: "Contract", recipients: ["Ann", "Bo"] });
  assert.deepEqual(bulkChanges({ document_date: "2025-03-04" }), { document_date: "2025-03-04", date_precision: "day" });
  const result = { changed: ["EV-1"], unchanged: ["EV-2"], missing: ["EV-9"], locked: [], before: { "EV-1": { document_type: "" } } };
  assert.equal(bulkText(result), "1 item changed. 1 item already matched. Unavailable in this case — EV-9.");
  assert.equal(bulkText({ ...result, preview: true }), "1 item will change. 1 item already match. Unavailable in this case — EV-9.");
  assert.deepEqual(undoRequest(result), { restore: { "EV-1": { document_type: "" } } });
  assert.equal(undoRequest({ ...result, before: {} }), undefined);
});

test("the table is wide enough for every fixed column and a readable title", () => {
  const cols = [{ width: 92 }, { width: TITLE_MIN_WIDTH }, { width: 116 }, { width: 54 }, {}];
  assert.equal(tableWidth(cols, 34), 34 + 92 + TITLE_MIN_WIDTH + 116 + 54);
  assert.equal(tableWidth([{ width: 92 }, { width: 420 }, { width: 54 }], 34), 600);
});

test("stored file column widths are rounded, bounded, and ignored when invalid", () => {
  assert.equal(fileColumnWidth(324.7, TITLE_MIN_WIDTH, 120), 325);
  assert.equal(fileColumnWidth(16, TITLE_MIN_WIDTH, 120), 120);
  assert.equal(fileColumnWidth(3000, TITLE_MIN_WIDTH, 120), 1200);
  assert.equal(fileColumnWidth("400", TITLE_MIN_WIDTH, 120), TITLE_MIN_WIDTH);
  assert.equal(fileColumnWidth(Infinity, TITLE_MIN_WIDTH, 120), TITLE_MIN_WIDTH);
});

test("less-used columns step aside in order until the table fits, and come back when there is room", () => {
  const columns = [
    { key: "label", width: 92 }, { key: "title" }, { key: "date", width: 116 }, { key: "type", width: 110 },
    { key: "author", width: 130 }, { key: "events", width: 84 }, { key: "reviewed", width: 112 },
  ];
  const full = 34 + 92 + TITLE_ROOM + 116 + 110 + 130 + 84 + 112;
  assert.deepEqual(stepAside(columns, full, 34), []);
  assert.deepEqual(stepAside(columns, full - 1, 34), ["events"]);
  assert.deepEqual(stepAside(columns, full - 85, 34), ["events", "author"]);
  assert.deepEqual(stepAside(columns, 100, 34), ["events", "author", "type"]);
  assert.deepEqual(stepAside(columns, 0, 34), []);
});
