import assert from "node:assert/strict";
import test from "node:test";
import { firstBox, fitBox, startBox } from "./floatBox.ts";
import { closePop, openPop, popFromUrl, popUrl, readItems, shrinkPop, type OpenPop } from "./popWindows.ts";

const item = (id: string) => ({ kind: "file", code: "C1", id });
const ids = (list: OpenPop[], small: boolean) => list.filter((p) => p.small === small).map((p) => p.item.id);

test("a window stays on the screen and opens where it was left", () => {
  assert.deepEqual(firstBox(1440, 900), { x: 940, y: 260, w: 480, h: 620 });
  assert.deepEqual(fitBox({ x: -50, y: 5000, w: 480, h: 620 }, 1000, 800), { x: 8, y: 172, w: 480, h: 620 });
  assert.deepEqual(fitBox({ x: 700, y: 10, w: 900, h: 100 }, 400, 500), { x: 8, y: 10, w: 384, h: 300 });
  assert.deepEqual(startBox({ x: 100, y: 100, w: 400, h: 400 }, 1440, 900), { x: 100, y: 100, w: 400, h: 400 });
  assert.deepEqual(startBox({ x: "a" }, 1440, 900), firstBox(1440, 900));
  assert.deepEqual(startBox(null, 1440, 900, 480, 1), { x: 908, y: 228, w: 480, h: 620 });
});

test("three windows stand open; the one used longest ago shrinks for a fourth", () => {
  let list: OpenPop[] = [];
  for (const id of ["a", "b", "c"]) list = openPop(list, item(id));
  list = openPop(list, item("a")); // used again
  list = openPop(list, item("d"));
  assert.deepEqual(ids(list, false).sort(), ["a", "c", "d"]);
  assert.deepEqual(ids(list, true), ["b"]);
  list = openPop(list, item("b"));
  assert.deepEqual(ids(list, true), ["c"]);
  assert.equal(list.length, 4);
  assert.deepEqual(ids(closePop(shrinkPop(list, item("a")), item("b")), false), ["d"]);
});

test("a separate window's address holds any item, and nothing else is read as one", () => {
  const odd = { kind: "message", code: "C 1", id: "12/3?#" };
  const url = new URL(popUrl(odd, "w1"), "http://x");
  assert.deepEqual(popFromUrl(url.pathname, url.search), { item: odd, from: "w1" });
  assert.equal(popFromUrl("/c/C1/evidence", ""), null);
  assert.equal(popFromUrl("/pop/C1/file", ""), null);
  assert.deepEqual(readItems('[{"kind":"file","code":"C1","id":"EV-1"},{"kind":1},null]'), [item("EV-1")]);
  assert.deepEqual(readItems("nonsense"), []);
});
