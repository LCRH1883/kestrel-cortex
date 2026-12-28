import assert from "node:assert/strict";
import test from "node:test";
import { onRefused, reportRefused, writeStarted, writing } from "../../../api-client/src/sessionSignals.ts";
import { clock, nextStep } from "./sessionLimits.ts";

const MIN = 60_000;
const FAR = 1000 * MIN;

test("without an idle time, only the longest sign-in counts", () => {
  assert.deepEqual(nextStep(500 * MIN, 0, null, FAR), { kind: "none" });
  assert.deepEqual(nextStep(FAR - 10 * MIN, 0, null, FAR), { kind: "ending", left: 10 * MIN });
  assert.deepEqual(nextStep(FAR, FAR, null, FAR), { kind: "over", why: "longest" });
});

test("idle: warns two minutes before, then ends", () => {
  assert.deepEqual(nextStep(13 * MIN - 1, 0, 15 * MIN, FAR), { kind: "none" });
  assert.deepEqual(nextStep(13 * MIN, 0, 15 * MIN, FAR), { kind: "idle", left: 2 * MIN });
  assert.deepEqual(nextStep(15 * MIN, 0, 15 * MIN, FAR), { kind: "over", why: "idle" });
});

test("typing moves the idle end, never the longest end", () => {
  assert.deepEqual(nextStep(15 * MIN, 14 * MIN, 15 * MIN, FAR), { kind: "none" });
  assert.deepEqual(nextStep(FAR + 1, FAR, 15 * MIN, FAR), { kind: "over", why: "longest" });
});

test("a computer that slept past the end is over at once", () => {
  assert.deepEqual(nextStep(600 * MIN, 0, 15 * MIN, FAR), { kind: "over", why: "idle" });
});

test("the countdown reads as minutes and seconds", () => {
  assert.equal(clock(105_000), "1:45");
  assert.equal(clock(8_200), "0:09");
  assert.equal(clock(-5), "0:00");
});

test("a write counts until it is answered, once", () => {
  const first = writeStarted();
  const second = writeStarted();
  first();
  first();
  assert.equal(writing(), true);
  second();
  assert.equal(writing(), false);
});

test("a refused request is heard until the listener leaves", () => {
  let heard = 0;
  const stop = onRefused(() => (heard += 1));
  reportRefused();
  stop();
  reportRefused();
  assert.equal(heard, 1);
});
