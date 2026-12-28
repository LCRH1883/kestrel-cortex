import assert from "node:assert/strict";
import test from "node:test";
import type { GraphEdge, GraphNode } from "../api.ts";
import { mapLayers } from "./layers.ts";

const node = (id: string, root = false) => ({ id, root }) as GraphNode;
const edge = (source: string, target: string) => ({ id: `${source}-${target}`, source, target }) as GraphEdge;

test("starting point first, then each step, following the arrows in a row", () => {
  const nodes = [node("late"), node("early"), node("inc", true), node("passage")];
  const edges = [edge("late", "inc"), edge("early", "inc"), edge("early", "late"), edge("passage", "late")];
  assert.deepEqual(mapLayers(nodes, edges), [["inc"], ["early", "late"], ["passage"]]);
});

test("too wide, or a record on its own: no rows", () => {
  const some = Array.from({ length: 6 }, (_, i) => node(`e${i}`));
  assert.deepEqual(mapLayers([node("inc", true), ...some], some.map((n) => edge(n.id, "inc")))?.map((r) => r.length), [1, 3, 3]);
  const many = Array.from({ length: 13 }, (_, i) => node(`e${i}`));
  assert.equal(mapLayers([node("inc", true), ...many], many.map((n) => edge(n.id, "inc"))), undefined);
  assert.equal(mapLayers([node("inc", true), node("alone")], []), undefined);
  assert.equal(mapLayers([], []), undefined);
});

test("a circle of arrows still lists every record once", () => {
  const nodes = [node("inc", true), node("a"), node("b")];
  assert.deepEqual(mapLayers(nodes, [edge("a", "inc"), edge("b", "inc"), edge("a", "b"), edge("b", "a")]), [["inc"], ["a", "b"]]);
});
