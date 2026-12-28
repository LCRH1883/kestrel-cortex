import assert from "node:assert/strict";
import test from "node:test";
import { idleWords, lengthWords, recoveryWords } from "./protectionWords.ts";

test("idle times read as plain words", () => {
  assert.deepEqual([0, 15, 60, 120].map(idleWords), ["Never", "15 minutes", "1 hour", "2 hours"]);
});

test("the longest sign-in reads in the largest whole unit", () => {
  assert.deepEqual([12, 24, 72, 168, 336].map(lengthWords), ["12 hours", "1 day", "3 days", "1 week", "2 weeks"]);
});

test("few recovery codes left says what to do", () => {
  assert.equal(recoveryWords(10), "10 left");
  assert.equal(recoveryWords(2), "2 left. Make new ones soon.");
  assert.match(recoveryWords(0), /^None left/);
});
