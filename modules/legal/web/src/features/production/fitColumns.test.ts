import assert from "node:assert/strict";
import test from "node:test";
import { fitColumns } from "./fitColumns.ts";

const defs = [
  { key: "number", title: "Number", defaultWidth: 100 },
  { key: "title", title: "Document", defaultWidth: 250, minWidth: 120, required: true },
  { key: "pages", title: "Pages", defaultWidth: 60 },
  { key: "check", title: "Check", defaultWidth: 140 },
  { key: "format", title: "Format", defaultWidth: 90, defaultVisible: false },
];
const shown = (room: number) => fitColumns(defs, room, "title", ["pages"]).filter((d) => d.defaultVisible !== false).map((d) => [d.key, d.defaultWidth]);

test("the wide column takes the room that is left", () => {
  assert.deepEqual(shown(650), [["number", 100], ["title", 350], ["pages", 60], ["check", 140]]);
});

test("a less-used column steps aside when there is no room", () => {
  assert.deepEqual(shown(380), [["number", 100], ["title", 140], ["check", 140]]);
});

test("nothing changes before the room is known, and the wide column keeps its least width", () => {
  assert.equal(fitColumns(defs, 0, "title", ["pages"]), defs);
  assert.deepEqual(shown(200)[1], ["title", 120]);
});
