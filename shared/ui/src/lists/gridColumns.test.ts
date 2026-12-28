import test from "node:test";
import assert from "node:assert/strict";
import {
  arrange, checkState, chooserMatches, countLine, defaultLayout, moveColumn, normalizeLayout, placeColumn, setWidth,
  toggleColumn, togglePin, type GridColumnDef,
} from "./gridColumns.ts";

const defs: GridColumnDef[] = [
  { key: "date", title: "Date", defaultWidth: 160, minWidth: 100, maxWidth: 300 },
  { key: "event", title: "Event", defaultWidth: 380, required: true },
  { key: "people", title: "People", defaultWidth: 180 },
  { key: "notes", title: "Notes", defaultWidth: 200, defaultVisible: false },
];

test("default layout shows the default columns and pins what is asked", () => {
  const layout = defaultLayout(defs, ["date"]);
  assert.deepEqual(layout.columns, ["date", "event", "people"]);
  assert.deepEqual(layout.pinned, ["date"]);
  assert.equal(layout.density, "comfortable");
});

test("chooser: show, hide, reorder, drag, pin; required columns stay", () => {
  let layout = defaultLayout(defs);
  layout = toggleColumn(defs, layout, "notes");
  assert.deepEqual(layout.columns, ["date", "event", "people", "notes"]);
  layout = toggleColumn(defs, layout, "event");
  assert.ok(layout.columns.includes("event"), "a required column cannot be hidden");
  layout = moveColumn(layout, "notes", -1);
  assert.deepEqual(layout.columns, ["date", "event", "notes", "people"]);
  assert.equal(moveColumn(layout, "date", -1), layout, "moving past the edge changes nothing");
  layout = placeColumn(layout, "people", "date");
  assert.deepEqual(layout.columns, ["people", "date", "event", "notes"]);
  layout = togglePin(layout, "event");
  assert.deepEqual(arrange(defs, layout).map((c) => [c.key, c.pinned]),
    [["event", true], ["people", false], ["date", false], ["notes", false]]);
  layout = toggleColumn(defs, layout, "people");
  assert.deepEqual(layout.columns, ["date", "event", "notes"]);
  layout = toggleColumn(defs, layout, "people");
  assert.deepEqual(layout.columns, ["date", "event", "people", "notes"], "a column comes back in its own place");
});

test("widths are clamped and a default width is not stored", () => {
  let layout = setWidth(defs, defaultLayout(defs), "date", 1000);
  assert.equal(arrange(defs, layout)[0].width, 300);
  layout = setWidth(defs, layout, "date", 160);
  assert.deepEqual(layout.widths, {});
  const restored = normalizeLayout(defs, { columns: ["secret", "people"], widths: { date: 5, secret: 9 }, pinned: ["people", "x"] });
  assert.deepEqual(restored.columns, ["people", "event"]);
  assert.deepEqual(restored.widths, { date: 100 });
  assert.deepEqual(restored.pinned, ["people"]);
});

test("search, three-state check and the count line", () => {
  assert.deepEqual(chooserMatches(defs, " peo ").map((d) => d.key), ["people"]);
  assert.equal(chooserMatches(defs, "").length, 4);
  assert.equal(checkState(0, 5), "none");
  assert.equal(checkState(2, 5), "some");
  assert.equal(checkState(5, 5), "all");
  assert.equal(countLine(18, 212, ["event", "events"]), "18 of 212 events");
  assert.equal(countLine(1, 1, ["event", "events"]), "1 event");
});
