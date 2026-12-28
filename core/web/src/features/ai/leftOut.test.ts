import assert from "node:assert/strict";
import { test } from "node:test";
import { leftOutPlaces, leftOutWords, LEFT_OUT_LIMITS, placeWords } from "./leftOut.ts";

const place = (label: string, page = 1) => ({ label, version: 1, page, anchor_id: null });

test("one passage and several are said in words", () => {
  assert.match(leftOutWords([place("EV-1")]), /^A document contains text addressed to an AI\. That passage was not given to the AI\./);
  assert.match(leftOutWords([place("EV-1"), place("EV-1", 2)]), /^A document contains .* Those passages were not given/);
  assert.match(leftOutWords([place("EV-1"), place("EV-2")]), /^2 documents contain/);
  assert.equal(placeWords(place("EV-1", 3)), "EV-1, p. 3");
});

test("nothing promises that every such text is found", () => {
  assert.match(LEFT_OUT_LIMITS, /not every one/);
});

test("anything that is not a place is ignored", () => {
  assert.deepEqual(leftOutPlaces(undefined), []);
  assert.deepEqual(leftOutPlaces([null, {}, place("EV-1")]), [place("EV-1")]);
});
