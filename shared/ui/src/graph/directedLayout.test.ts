import assert from "node:assert/strict";
import { test } from "node:test";
import { directedLayout, type GraphEdge } from "./directedLayout.ts";

const node = (id: number) => ({ id, label: "Node " + id, href: "/items/" + id });
const link = (id: number, source: number, target: number): GraphEdge =>
  ({ id, source, target, label: "Connects", annotation: "Medium", href: "/links/" + id });

test("parallel, reciprocal and loop edges retain distinct hit locations and original destinations", () => {
  const links = [link(1, 1, 2), link(2, 2, 1), link(3, 1, 2), link(4, 2, 2), link(5, 2, 2)];
  const nodes = [node(1), node(2)];
  const layout = directedLayout(nodes, links);
  assert.deepEqual(layout, directedLayout([...nodes].reverse(), [...links].reverse()));
  const { edges } = layout.components[0];
  assert.deepEqual(edges.map(e => [e.source, e.target, e.href]), links.map(e => [e.source, e.target, e.href]));
  assert.equal(new Set(edges.map(e => e.path)).size, links.length);
  // The two forward arrows and the two loops must have independently visible arrowheads.
  const arrowTip = (index: number) => edges[index].path.split(" ").slice(-2).join(" ");
  assert.notEqual(arrowTip(0), arrowTip(2));
  assert.notEqual(arrowTip(3), arrowTip(4));
  for (let i = 0; i < edges.length; i++) for (const other of edges.slice(i + 1)) {
    const e = edges[i];
    assert.ok(Math.abs(e.x - other.x) >= (e.width + other.width) / 2 || Math.abs(e.y - other.y) >= (e.height + other.height) / 2);
  }
});

test("disconnected groups keep separate drawing bounds, and missing endpoints produce no phantom links", () => {
  const { components, width, height } = directedLayout([1, 2, 3, 4, 5].map(node),
    [link(1, 1, 2), link(2, 4, 3), link(3, 2, 99)]);
  assert.deepEqual(components.map(c => c.nodes.map(n => n.id)), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(components.flatMap(c => c.edges.map(e => e.id)), [1, 2]);
  assert.ok(width > 0 && height > 0);
  assert.ok(components.every((c, i) => !i || c.top + c.y > components[i - 1].top + components[i - 1].y + components[i - 1].height));
});
