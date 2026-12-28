import assert from "node:assert/strict";
import { test } from "node:test";
import {
  filterThings, groupThings, KIND_ORDER, kindGlyph, kindName, kindOptions, mergeOptionLabel, parseAliases, thingCountLabel,
} from "./thingWords.ts";

const t = (id: number, kind: string, name: string, event_count = 0) => ({ id, kind, name, event_count });

test("each kind has its own shape", () => {
  assert.deepEqual(KIND_ORDER.map(kindGlyph), ["⌖", "▣", "▤", "◇"]);
  assert.equal(kindGlyph("something new"), "◇");
});

test("things are grouped by kind in a fixed order, empty groups left out, names sorted", () => {
  const groups = groupThings([t(1, "object", "Container 448121"), t(2, "place", "Terminal 3 gate"),
    t(3, "object", "Container 448120"), t(4, "other", "Ostrand order"), t(5, "place", "Pier 7 warehouse")]);
  assert.deepEqual(groups.map((g) => [g.kind, g.label, g.items.map((i) => i.id)]), [
    ["place", "Places", [5, 2]],
    ["object", "Objects", [3, 1]],
    ["other", "Other", [4]],
  ]);
});

test("a search narrows the groups by name, short name and aliases", () => {
  const items = [{ ...t(1, "place", "Pier 7 warehouse"), short_name: "Pier 7", aliases: ["P7 yard"] },
    t(2, "object", "Container 448120")];
  assert.deepEqual(groupThings(items, "p7").flatMap((g) => g.items.map((i) => i.id)), [1]);
  assert.deepEqual(groupThings(items, "  ").flatMap((g) => g.items.map((i) => i.id)), [1, 2]);
});

test("aliases are typed separated by commas or new lines", () => {
  assert.deepEqual(parseAliases("the pier, P7 yard\n\n the pier "), ["the pier", "P7 yard"]);
});

test("counts are in words", () => {
  assert.equal(thingCountLabel(0), "No events");
  assert.equal(thingCountLabel(1), "1 event");
  assert.equal(thingCountLabel(9), "9 events");
});

test("merge options name the other record and its kind in sentence case, singular", () => {
  assert.equal(kindName("place"), "Place");
  assert.equal(kindName("document_not_held"), "Document not held");
  assert.equal(kindName("unknown"), "Other");
  assert.equal(mergeOptionLabel({ kind: "place", name: "Lee's balcony (unit 4B)" }), "Lee's balcony (unit 4B) · Place");
  assert.equal(mergeOptionLabel({ kind: "object", name: "Membrane sample" }), "Membrane sample · Object");
});

test("the list filters by search and kind, sorted by name", () => {
  const all = [t(1, "place", "Pier"), t(2, "object", "Anchor"), t(3, "place", "Boathouse"), t(4, "mystery", "Crate")];
  assert.deepEqual(filterThings(all).map((x) => x.id), [2, 3, 4, 1]);
  assert.deepEqual(filterThings(all, "", "place").map((x) => x.id), [3, 1]);
  assert.deepEqual(filterThings(all, "", "other").map((x) => x.id), [4]);
  assert.deepEqual(filterThings(all, "bo", "place").map((x) => x.id), [3]);
});

test("kind options carry counts and skip kinds with none", () => {
  const all = [t(1, "place", "Pier"), t(2, "place", "Dock"), t(3, "mystery", "Crate")];
  assert.deepEqual(kindOptions(all), [
    { value: "place", label: "Place", count: 2 },
    { value: "other", label: "Other", count: 1 },
  ]);
});
