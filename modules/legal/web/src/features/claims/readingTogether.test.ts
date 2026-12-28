import assert from "node:assert/strict";
import test from "node:test";
import { MOST_LOOKS, readingNote, readingState, shownResult } from "./readingTogether.ts";

const reading = { reading_together: true, list: "first" };
const done = { list: "newest" };

test("nothing is said when no passages are being read together", () => {
  assert.equal(readingState({}, undefined, 0), "none");
  assert.equal(readingState(undefined, undefined, 0), "none");
  assert.equal(readingNote("none", false), "");
});

test("it says so while reading and stops looking after a few minutes", () => {
  assert.equal(readingState(reading, reading, 3), "reading");
  assert.equal(readingState(reading, undefined, 0), "reading");
  assert.equal(readingState(reading, reading, MOST_LOOKS), "later");
  assert.match(readingNote("later", false), /again later/);
});

test("the finished list replaces the first one, but never under a chosen copy", () => {
  assert.equal(readingState(reading, done, MOST_LOOKS), "ready");
  assert.equal(shownResult(reading, done, false), done);
  assert.equal(shownResult(reading, done, true), reading);
  assert.equal(shownResult(reading, reading, false), reading);
  assert.equal(readingNote("ready", false), "");
  assert.match(readingNote("ready", true), /Find evidence again/);
});
