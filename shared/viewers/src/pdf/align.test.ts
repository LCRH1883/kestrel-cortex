import assert from "node:assert/strict";
import { test } from "node:test";
import { align } from "./align.ts";

const STORED = "8. Widgets lost sales.\nThe Defendant kept 120 units of Widgets stock.\n(a) 40 units";

test("a selection matches the stored text, ignoring spacing", () => {
  const r = align(STORED, [], "Widgets  lost\nsales.", []);
  assert.ok(r.ok && STORED.slice(r.start, r.end) === "Widgets lost sales.");
});

test("a printed number the stored text lost is dropped from the start of the selection", () => {
  const r = align(STORED, [], "9. The Defendant kept 120 units of Widgets stock.", []);
  assert.ok(r.ok, "matched");
  assert.equal(STORED.slice(r.start, r.end), "The Defendant kept 120 units of Widgets stock.");
});

test("a number that is in the stored text is kept", () => {
  const r = align(STORED, [], "8. Widgets lost sales.", []);
  assert.ok(r.ok && STORED.slice(r.start, r.end) === "8. Widgets lost sales.");
});

test("text that is not on the page still fails", () => {
  assert.equal(align(STORED, [], "9. Something else entirely.", []).ok, false);
});
