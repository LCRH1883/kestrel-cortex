import test from "node:test";
import assert from "node:assert/strict";
import { activeFacets, facetPills, facetSections, nextTabIndex, orderTabs, removeFacet, toggleFacet, type FacetField, splitTabs } from "./listBar.ts";

const fields: FacetField[] = [
  { key: "kind", label: "Kind", section: "File", multiple: false,
    options: [{ value: "email", label: "Email", count: 4 }, { value: "pdf", label: "PDF", count: 2 }] },
  { key: "tag", label: "Tag", section: "Tags", options: [{ value: "key", label: "key" }, { value: "late", label: "late" }] },
  { key: "flag", label: "Review flag", section: "File", multiple: false, options: [{ value: "any", label: "Any review flag" }] },
];

test("starred tabs come first, otherwise the given order is kept", () => {
  const tabs = [{ key: "a" }, { key: "b", starred: true }, { key: "c" }, { key: "d", starred: true }];
  assert.deepEqual(orderTabs(tabs).map((t) => t.key), ["b", "d", "a", "c"]);
  assert.deepEqual(orderTabs([{ key: "x" }]).map((t) => t.key), ["x"]);
});

test("arrow keys move between tabs and wrap; Home and End jump", () => {
  assert.equal(nextTabIndex(0, "ArrowRight", 3), 1);
  assert.equal(nextTabIndex(2, "ArrowRight", 3), 0);
  assert.equal(nextTabIndex(0, "ArrowLeft", 3), 2);
  assert.equal(nextTabIndex(1, "Home", 3), 0);
  assert.equal(nextTabIndex(1, "End", 3), 2);
  assert.equal(nextTabIndex(1, "Enter", 3), null);
  assert.equal(nextTabIndex(0, "ArrowRight", 0), null);
});

test("a pill reads as text: field label and the chosen options' labels", () => {
  assert.deepEqual(facetPills(fields, { kind: ["email"], tag: ["key", "late"], flag: [] }), [
    { key: "kind", text: "Kind: Email" },
    { key: "tag", text: "Tag: key, late" },
  ]);
  // A value no longer offered still shows (so it can be removed).
  assert.deepEqual(facetPills(fields, { kind: ["scan"] }), [{ key: "kind", text: "Kind: scan" }]);
  // A field the screen no longer offers is left out.
  assert.deepEqual(facetPills(fields, { gone: ["x"] }), []);
});

test("choosing an option: multi-select toggles, single-select replaces or clears", () => {
  assert.deepEqual(toggleFacet({}, fields[1], "key"), { tag: ["key"] });
  assert.deepEqual(toggleFacet({ tag: ["key"] }, fields[1], "late"), { tag: ["key", "late"] });
  assert.deepEqual(toggleFacet({ tag: ["key", "late"] }, fields[1], "key"), { tag: ["late"] });
  assert.deepEqual(toggleFacet({ kind: ["email"] }, fields[0], "pdf"), { kind: ["pdf"] });
  assert.deepEqual(toggleFacet({ kind: ["email"] }, fields[0], "email"), { kind: [] });
});

test("removing a pill clears only that field", () => {
  assert.deepEqual(removeFacet({ kind: ["email"], tag: ["key"] }, "kind"), { kind: [], tag: ["key"] });
  assert.equal(activeFacets({ kind: [], tag: ["key"] }), 1);
  assert.equal(activeFacets({}), 0);
});

test("fields group by section in first-seen order", () => {
  assert.deepEqual(facetSections(fields).map((s) => [s.section, s.fields.map((f) => f.key)]),
    [["File", ["kind", "flag"]], ["Tags", ["tag"]]]);
  assert.deepEqual(facetSections([{ key: "a", label: "A", options: [] }]).map((s) => s.section), [""]);
});

test("seven or more tabs become five and More, and the open tab always shows", () => {
  const tabs = "abcdefgh".split("").map((key) => ({ key }));
  const keys = (list: { key: string }[]) => list.map((t) => t.key).join("");
  assert.equal(splitTabs(tabs.slice(0, 6), null).more.length, 0);
  assert.equal(keys(splitTabs(tabs, "b").shown), "abcde");
  assert.equal(keys(splitTabs(tabs, "b").more), "fgh");
  assert.equal(keys(splitTabs(tabs, "g").shown), "abcdg");
  assert.equal(keys(splitTabs(tabs, "g").more), "efh");
});

test("compact tabs keep the first and selected views, with the other counts under More", () => {
  const tabs = ["all", "none", "denied", "partly", "admitted", "unknown"].map((key, count) => ({ key, count }));
  assert.deepEqual(splitTabs(tabs, "all", true).shown, tabs.slice(0, 2));
  assert.deepEqual(splitTabs(tabs, "partly", true), {
    shown: [tabs[0], tabs[3]], more: [tabs[1], tabs[2], tabs[4], tabs[5]],
  });
  assert.deepEqual(splitTabs(tabs.slice(0, 3), null, true).more, []);
  assert.deepEqual(splitTabs(tabs, "partly").more, []);
});
