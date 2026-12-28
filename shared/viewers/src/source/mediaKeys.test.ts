// Run: node --test shared/viewers/src/source/mediaKeys.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { follows, keyAction, lineAt, lineRange, parseTime, scrollFor, shortClock, spokenTime } from "./mediaKeys.ts";

describe("player keys", () => {
  it("plays, pauses and skips", () => {
    assert.deepEqual([" ", "k", "K", "j", "l"].map((k) => keyAction(k, "other")), ["toggle", "toggle", "toggle", "back", "forward"]);
  });
  it("leaves Space to a control and every letter to a field", () => {
    assert.equal(keyAction(" ", "control"), null);
    assert.equal(keyAction(" ", "line"), null);
    assert.equal(keyAction("k", "control"), "toggle");
    for (const k of [" ", "k", "j", "l", "ArrowDown"]) assert.equal(keyAction(k, "field"), null);
  });
  it("moves between lines, but not from the slider or a menu button", () => {
    assert.equal(keyAction("ArrowDown", "line"), "line-down");
    assert.equal(keyAction("ArrowUp", "line"), "line-up");
    assert.equal(keyAction("ArrowUp", "slider"), null);
    assert.equal(keyAction("ArrowDown", "control"), null);
    assert.equal(keyAction(" ", "slider"), "toggle");
  });
  it("leaves shortcuts with Ctrl, Alt or Command alone", () => assert.equal(keyAction("k", "other", true), null));
});

describe("times", () => {
  it("reads what a person types", () => {
    assert.deepEqual(["5:24", "1:02:03", " 90 ", "0:06.5", "75:00"].map(parseTime), [324, 3723, 90, 6.5, 4500]);
    for (const bad of ["", "abc", "5:", ":24", "5:75", "1:60:00", "1:2:3:4", "-5", "5:2x"]) assert.equal(parseTime(bad), null, bad);
  });
  it("writes them short and says them in full", () => {
    assert.deepEqual([0, 324.9, 3723, 10930].map(shortClock), ["0:00", "5:24", "1:02:03", "3:02:10"]);
    assert.equal(spokenTime(324), "5 minutes 24 seconds");
    assert.equal(spokenTime(3601), "1 hour 1 second");
    assert.equal(spokenTime(0), "0 seconds");
  });
});

describe("lines", () => {
  const LINES = [{ start: 1, end: 3 }, { start: 4, end: 9 }, { start: 9, end: 12 }];
  it("finds the line being said, also in the pause after it", () => {
    assert.deepEqual([0, 1, 3.5, 4, 100].map((t) => lineAt(LINES, t)), [-1, 0, 0, 1, 2]);
    assert.equal(lineAt([], 1), -1);
  });
  it("marks from the first line to the second, in either order", () => {
    assert.deepEqual(lineRange(LINES, 0, 1), { start: 1, end: 9 });
    assert.deepEqual(lineRange(LINES, 2, 1), { start: 4, end: 12 });
  });
});

describe("following the sound", () => {
  it("stops when scrolled by hand and starts again when asked, or when the time is moved", () => {
    assert.equal(follows(true, "scrolled"), false);
    assert.equal(follows(false, "scrolled"), false);
    assert.equal(follows(false, "asked"), true);
    assert.equal(follows(false, "moved"), true);
  });
  it("moves only when the line leaves the easy part of the view", () => {
    const view = { top: 1000, height: 400 };
    assert.equal(scrollFor({ top: 1100, height: 40 }, view), null);
    assert.equal(scrollFor({ top: 1380, height: 40 }, view), 1260);
    assert.equal(scrollFor({ top: 20, height: 40 }, view), 0);
  });
});
