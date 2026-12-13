import assert from "node:assert/strict";
import { it } from "node:test";
import { loadAnnotations } from "./loadAnnotations.ts";

it("includes passage 501 and counts notes returned in every batch once", async () => {
  const ids = Array.from({ length: 501 }, (_, i) => i + 1);
  const calls: number[] = [];
  const rows = await loadAnnotations(ids.join(","), async anchors => {
    const batch = anchors.split(",").map(Number);
    calls.push(batch.length);
    return [{ anchor_id: 700 }, ...batch.map(anchor_id => ({ anchor_id }))];
  });
  assert.deepEqual(calls, [500, 1]);
  assert.equal(rows.length, 502);
  assert.equal(rows.at(-1)?.anchor_id, 501);
});

it("loads ordinary notes when no passage has been cited", async () => {
  const notes = [{ anchor_id: 7 }];
  assert.deepEqual(await loadAnnotations("", async () => notes), notes);
});
