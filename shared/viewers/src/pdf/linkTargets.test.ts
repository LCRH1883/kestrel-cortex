import assert from "node:assert/strict";
import { test } from "node:test";
import { byPassage, passageTargets, samePassage } from "./linkTargets.ts";
import type { AnchorSegment } from "./types.ts";

const segments = [{ page: 1, block_id: 30, start: 8, end: 16, rects: [] }];
const anchor = { id: 12, label: "EV-01", version: 1, kind: "text" as const, description: "", segments };
const use = { anchor_id: 12, anchor_kind: anchor.kind, label: anchor.label, version: 1, quote: "delivery", segments };
const uses = [
  { ...use, claim: "A1", proposition: null },
  { ...use, claim: null, proposition: { id: 21, local_id: "P2", text: "A delivery arrived." } },
  { ...use, anchor_id: 18, segments: [{ ...segments[0], block_id: 33 }], claim: "A3", proposition: null },
];

test("a preselected target is cleared only if this passage is already linked to it", () => {
  const first = passageTargets(uses, anchor, "claim:A1");
  assert.equal(first.selected, undefined);
  assert.deepEqual([...first.linked], ["claim:A1", "prop:P2"]);
  assert.equal(passageTargets(uses, anchor, "prop:P2").selected, undefined);
  assert.equal(passageTargets(uses, anchor, "claim:A3").selected, "claim:A3");
  assert.equal(passageTargets(uses, null, "claim:A1").selected, undefined);
});

test("a link with both targets reserves each once and leaves other targets available", () => {
  const both = { ...uses[0], proposition: uses[1].proposition };
  const targets = passageTargets([both, both], anchor, "prop:P5");
  assert.deepEqual([...targets.linked], ["claim:A1", "prop:P2"]);
  assert.equal(targets.selected, "prop:P5");
});

test("reselecting the same text in a new session is recognized by its exact location", () => {
  const selected = { ...anchor, id: 99 };
  assert.equal(passageTargets(uses, selected, "claim:A1").selected, undefined);
  assert.equal(samePassage(selected, { ...use, version: 2 }), false);
  assert.equal(samePassage(selected, { ...use, segments: [{ ...segments[0], start: 7 }] }), false);
  assert.equal(samePassage(selected, { ...use, segments: [...segments, ...segments] }), false);
});

test("different descriptions and regions of one picture remain independently linkable", () => {
  const region: AnchorSegment[] = [{ page: 1, block_id: null, start: null, end: null, rects: [[0, 0, 1, 1]] }];
  const picture = { ...anchor, id: 99, kind: "region" as const, segments: region, description: "Parcel" };
  const prior = { ...use, anchor_kind: picture.kind, segments: region, quote: picture.description };
  assert.equal(samePassage(picture, prior), true);
  assert.equal(samePassage(picture, { ...prior, quote: "Doorstep" }), false);
  assert.equal(samePassage(picture, { ...prior, segments: [{ ...region[0], rects: [[0, 0, 0.5, 1]] }] }), false);
});

test("passage lists group repeated selections and keep separate versions and positions", () => {
  const secondTarget = { ...uses[1], anchor_id: 41 };
  const otherVersion = { ...uses[0], anchor_id: 42, version: 2 };
  const groups = byPassage([uses[0], secondTarget, uses[2], otherVersion]);
  assert.deepEqual(groups, [[uses[0], secondTarget], [uses[2]], [otherVersion]]);
  assert.equal(samePassage(anchor, { ...use, label: "EV-02" }), false);
  assert.equal(samePassage(anchor, { ...use, version: 2 }), false);
});
