// Run: node --test shared/viewers/src/source/peaks.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { barsFor, closeView, decodePeaks, nextView, placeIn, stripNote } from "./peaks.ts";

describe("bars", () => {
  it("keeps the loudest point of each bar's time", () => {
    const peaks = new Uint8Array(108_000); // three hours, silent but for one tenth of a second
    peaks[54_321] = 255;
    const bars = barsFor(peaks, 10, [0, 10_800], 200);
    assert.equal(bars.length, 200);
    assert.deepEqual(bars.map((b, i) => [b, i]).filter(([b]) => b > 0), [[1, 100]]);
  });
  it("draws only the part asked for, also when that has fewer points than bars", () => {
    assert.deepEqual(barsFor([0, 255, 0, 255], 1, [1, 3], 4), [1, 1, 0, 0]);
    assert.deepEqual(barsFor([255], 1, [0, 4], 4), [1, 0, 0, 0]); // the player may think it is longer
  });
  it("reads the server's bytes", () => assert.deepEqual([...decodePeaks(btoa("\x00\x7f\xff"))], [0, 127, 255]));
});

describe("two minutes around a time", () => {
  it("stays inside the recording", () => {
    assert.deepEqual(closeView(600, 3600), [540, 660]);
    assert.deepEqual(closeView(10, 3600), [0, 120]);
    assert.deepEqual(closeView(3590, 3600), [3480, 3600]);
  });
  it("moves on only when the time leaves it", () => {
    assert.deepEqual(nextView([540, 660], 659, 3600), [540, 660]);
    assert.deepEqual(nextView([540, 660], 661, 3600), [601, 721]);
    assert.deepEqual(nextView(null, 661, 3600), [0, 3600]);
    assert.deepEqual(nextView([0, 60], 5, 60), [0, 60]);
  });
});

describe("marks", () => {
  it("are placed in the part drawn, cut at its edges, or left out", () => {
    assert.deepEqual(placeIn([100, 200], 110, 120), { left: 10, width: 10 });
    assert.deepEqual(placeIn([100, 200], 50, 125), { left: 0, width: 25 });
    assert.equal(placeIn([100, 200], 10, 20), null);
    assert.equal(placeIn([0, 0], 0, 1), null);
  });
});

describe("the line under the strip", () => {
  it("says what is happening, and offers another try only when one can help", () => {
    assert.equal(stripNote("ready", "", true), null);
    assert.equal(stripNote(undefined, "", true), null);
    assert.equal(stripNote("working", "", false)?.working, true);
    assert.deepEqual(stripNote("failed", "no_sound", true), { text: "This video has no sound." });
    assert.equal(stripNote("failed", "unreadable", false)?.retry, true);
  });
});
