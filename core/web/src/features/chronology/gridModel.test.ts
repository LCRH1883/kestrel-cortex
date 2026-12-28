import test from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_LAYOUT, EMPTY_STATE, definitionOf, legacySort, isChanged, openingView, sortRows, stateOf, viewActions, viewCounts,
  visibleRows, type GridEvent, type SavedView,
} from "./gridModel.ts";

const ev = (id: number, over: Partial<GridEvent> = {}): GridEvent => ({
  id, description: `Event ${id}`, kind: "core", dated: true, disputed: false, notes: "", tags: [],
  created_at: `2026-01-0${id}`, claims: [], roles: [], accounts: [], ...over,
});
const rows = [
  ev(1, { claims: [{ case: "C1", claim: "A2" }], tags: ["key"] }),
  ev(2, { disputed: true, notes: "Check the gate log", roles: [{ party: { id: 7 } }] }),
  ev(3, { dated: false, claims: [{ case: "C2", claim: "A2" }] }),
];

test("filter rows read the event as this case sees it", () => {
  assert.deepEqual(visibleRows(rows, "C1", [{ field: "issue", op: "any", values: ["A2"] }]).map((e) => e.id), [1]);
  assert.deepEqual(visibleRows(rows, "C1", [{ field: "status", op: "any", values: ["disputed"] }]).map((e) => e.id), [2]);
  assert.deepEqual(visibleRows(rows, "C1", [{ field: "person", op: "any", values: ["7"] }]).map((e) => e.id), [2]);
  assert.deepEqual(visibleRows(rows, "C1", [{ field: "date", op: "empty" }]).map((e) => e.id), [3]);
  assert.deepEqual(visibleRows(rows, "C1", [], "gate").map((e) => e.id), [2]);
});

test("newest first keeps undated rows last; other sorts", () => {
  assert.deepEqual(sortRows(rows, "-date").map((e) => e.id), [2, 1, 3]);
  assert.deepEqual(sortRows(rows, "-added").map((e) => e.id), [3, 2, 1]);
  assert.equal(sortRows(rows, "date"), rows);
});

test("saved view state: changed, save changes, save as new, discard", () => {
  const view: SavedView = { id: 4, name: "Late delivery", revision: 1, starred: true,
    definition: { surface: "events", starred: true, filters: [{ field: "issue", op: "any", values: ["A2"] }],
      columns: DEFAULT_LAYOUT.columns, pinned: ["date"] } };
  const opened = stateOf(view.definition);
  assert.equal(isChanged(view, opened), false);
  assert.deepEqual(viewActions(view, opened), { saveChanges: false, saveAsNew: false, discard: false });
  const edited = { ...opened, layout: { ...opened.layout, density: "compact" as const } };
  assert.deepEqual(viewActions(view, edited), { saveChanges: true, saveAsNew: true, discard: true });
  assert.equal(definitionOf(edited).density, "compact");
  assert.equal(definitionOf(edited, true).starred, true);
  // No view open: the plain list can be saved as new once something changed.
  assert.deepEqual(viewActions(undefined, EMPTY_STATE), { saveChanges: false, saveAsNew: true, discard: false });
  assert.equal(openingView([{ ...view, starred: false }, view]), view);
  assert.deepEqual(viewCounts([view], rows, "C1"), { 4: 1 });
});

test("a saved definition survives a round trip", () => {
  const state = { ...EMPTY_STATE, sort: "-date" as const, q: "pier", filters: [{ field: "tag", op: "none" as const, values: ["old"] }] };
  assert.deepEqual(stateOf(definitionOf(state)), state);
});

test("old ?order links map to the date sorts", () => {
  assert.equal(legacySort("desc"), "-date");
  assert.equal(legacySort("asc"), "date");
  assert.equal(legacySort(null), null);
  assert.equal(legacySort("sideways"), null);
});

test("an own order is kept with the view, and events it leaves out follow by date", () => {
  const state = { ...EMPTY_STATE, sort: "custom" as const, order: [3, 1] };
  assert.deepEqual(sortRows(rows, "custom", [3, 1]).map((e) => e.id), [3, 1, 2]);
  assert.deepEqual(definitionOf(state).order, [3, 1]);
  assert.deepEqual(stateOf(definitionOf(state)), state);
  const view: SavedView = { id: 1, name: "Mine", revision: 1, starred: false, definition: definitionOf(state) };
  assert.equal(isChanged(view, state), false);
  assert.equal(isChanged(view, { ...state, order: [1, 3] }), true);
  // Back to a dated order: the own order goes with it.
  assert.equal("order" in definitionOf({ ...state, sort: "date" }), false);
});
