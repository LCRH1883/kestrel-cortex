import assert from "node:assert/strict";
import { test } from "node:test";
import { pauseLine, pauseUntil, peerLabel, peerTone, tomorrowMorning, waitingKinds, waitingLine } from "./syncPause.ts";

/** A zone that is `offset` hours from UTC, changing to `later` at an instant. */
const zone = (offset: number, change = Infinity, later = offset) => (at: Date) => {
  const p = new Date(at.getTime() + (at.getTime() >= change ? later : offset) * 3_600_000);
  return { d: p.getUTCDate(), h: p.getUTCHours(), mi: p.getUTCMinutes() };
};

test("until tomorrow morning is 08:00 of the next day where the app shows times", () => {
  const at = (iso: string, clock = zone(-7)) => tomorrowMorning(new Date(iso), clock).toISOString();
  assert.equal(at("2026-12-25T20:10:00Z"), "2026-12-26T15:00:00.000Z"); // 13:10 there
  assert.equal(at("2026-12-26T06:59:00Z"), "2026-12-26T15:00:00.000Z"); // 23:59 there
  assert.equal(at("2026-12-26T08:30:00Z"), "2026-12-27T15:00:00.000Z"); // 01:30 there: tomorrow, not today
  assert.equal(at("2026-12-31T20:00:00Z"), "2027-01-01T15:00:00.000Z");
  // The clocks go back an hour in the night: still 08:00 on the wall.
  const change = Date.parse("2026-11-01T06:00:00Z");
  assert.equal(at("2026-10-31T20:00:00Z", zone(-4, change, -5)), "2026-11-01T13:00:00.000Z");
});

test("the three choices", () => {
  const now = new Date("2026-12-25T20:10:00Z");
  assert.equal(pauseUntil("hour", now, zone(0))?.toISOString(), "2026-12-25T21:10:00.000Z");
  assert.equal(pauseUntil("resume", now, zone(0)), null);
  assert.equal(pauseUntil("morning", now, zone(0))?.toISOString(), "2026-12-26T08:00:00.000Z");
});

test("who paused it, until when, and what waits", () => {
  const pause = { since: "s", until: "2026-12-26T08:00:00Z", by: "admin", by_you: true };
  assert.equal(pauseLine(pause, () => "26 Dec 2026, 08:00"), "Paused by you until 26 Dec 2026, 08:00");
  assert.equal(pauseLine({ ...pause, by_you: false, until: null }, String), "Paused by admin until someone resumes it");
  assert.equal(pauseLine({ ...pause, by_you: false, by: null, until: null }, String), "Paused until someone resumes it");
  const some = (count: number, more = false) => ({ count, more, kinds: [] });
  assert.equal(waitingLine(some(14)), "14 changes waiting");
  assert.equal(waitingLine(some(1)), "1 change waiting");
  assert.equal(waitingLine(some(0)), "No changes waiting");
  assert.equal(waitingLine(some(1000, true)), "More than 1,000 changes waiting");
  assert.equal(waitingLine(null), "");
  const kinds = [{ kind: "tasks", count: 9 }, { kind: "notes", count: 5 }, { kind: "events", count: 2 }];
  assert.equal(waitingKinds({ count: 16, more: false, kinds }, 2), "tasks: 9, notes: 5, other: 2");
});

test("a pause is what the sidebar says, whatever the last run said", () => {
  const pause = { since: "s", until: null, by: null, by_you: false };
  assert.equal(peerLabel({ status: "synced", pause }), "Sync paused");
  assert.equal(peerTone({ status: "synced", pause }), "warning");
  assert.equal(peerLabel({ status: "synced", pause: null }), "Up to date");
  assert.equal(peerTone({ status: "synced" }), "ok");
});
