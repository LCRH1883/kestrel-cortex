import assert from "node:assert/strict";
import { test } from "node:test";
import { binderOrderView } from "./binderOrder.ts";

test("shows each document's new place, old place and tab", () => {
  const view = binderOrderView({
    binder: "Trial record", edition_number: 2, tabs: "in_order",
    sections: [
      { id: "1-5", volume: 1, label: "EV-0002", title: "Letter", tab: "A", was_tab: "B", was_position: 2, cover_sheet: true },
      { id: "1-1", volume: 1, withheld: true, tab: "B", was_tab: "A", was_position: 1 },
      { id: "2-1", volume: 2, tab: "", was_tab: "", was_position: 3, cover_sheet: true },
    ],
  });
  assert.equal(view.binder, "Trial record");
  assert.equal(view.edition, 2);
  assert.equal(view.volumes, 2);
  assert.equal(view.checkCovers, true);
  assert.deepEqual(view.rows.map((r) => [r.name, r.tab, r.moved]), [
    ["EV-0002 Letter", "Tab A (was Tab B)", "was 2nd"],
    ["A document you cannot open here", "Tab B (was Tab A)", "was 1st"],
    ["Cover or tab sheet", "", ""],
  ]);
});

test("a suggestion whose binder changed has no rows", () => {
  assert.deepEqual(binderOrderView({ binder: "Trial record" }).rows, []);
  assert.deepEqual(binderOrderView(null).rows, []);
});
