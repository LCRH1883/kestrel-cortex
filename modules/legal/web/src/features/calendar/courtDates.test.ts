import assert from "node:assert/strict";
import { test } from "node:test";
import { courtWallParts, editedTime, wallInput, wallText, type AppZone, type WallParts } from "./courtDates.ts";

test("an unchanged local minute never overwrites seconds or a repeated hour on the server", () => {
  const at = "2024-11-03T01:45";
  assert.equal(editedTime(at, at), undefined);
  assert.deepEqual(JSON.parse(JSON.stringify({ title: "Updated", start_at: editedTime(at, at) })), { title: "Updated" });
  assert.equal(editedTime("", at), null);
  assert.equal(editedTime("", ""), undefined);
  assert.equal(editedTime(at), at);
});

test("the selected offset applies only to the wall time the user confirmed", () => {
  const wall = "2024-11-03T01:45";
  for (const offset of ["-04:00", "-05:00", "+01:00"]) {
    const chosen = wall + ":00" + offset;
    assert.equal(editedTime(wall, "", chosen), chosen);
    assert.equal(editedTime(wall + ":00", "", chosen), chosen);
    assert.equal(editedTime(wall + ":15", "", chosen), wall + ":15");
    assert.equal(editedTime("2024-11-03T01:50", "", chosen), "2024-11-03T01:50");
    assert.equal(editedTime("", wall, chosen), null);
  }
});

/** The app's zone as the server's rules give it: BC on UTC−7 all year. */
const vancouver: AppZone = {
  name: "America/Vancouver",
  parts: (iso): WallParts | null => {
    const d = new Date(Date.parse(iso) - 7 * 3_600_000);
    return { y: d.getUTCFullYear(), mo: d.getUTCMonth() + 1, d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes() };
  },
};

test("a time sent in UTC reads in the court date's zone, not as the text says", () => {
  // The list sends the stored instant in UTC; the court sits at 09:30 Vancouver time.
  const p = courtWallParts("2027-01-14T16:30:00+00:00", "America/Vancouver", vancouver);
  assert.equal(wallText(p), "2027-01-14 09:30");
  assert.equal(wallInput(p), "2027-01-14T09:30");
  // The same instant with the offset the server writes on save reads the same.
  assert.equal(wallText(courtWallParts("2027-01-14T09:30:00-07:00", "America/Vancouver", vancouver)), "2027-01-14 09:30");
});

test("an all-day date keeps its day, even late in the UTC day", () => {
  assert.equal(wallText(courtWallParts("2027-01-15T06:00:00+00:00", "America/Vancouver", vancouver), true), "2027-01-14");
});

test("a date in another zone reads in that zone; no zone or no time falls back or is empty", () => {
  assert.equal(wallText(courtWallParts("2027-01-14T16:30:00+00:00", "America/Toronto", vancouver)), "2027-01-14 11:30");
  assert.equal(wallText(courtWallParts("2027-01-14T16:30:00+00:00", "", vancouver)), "2027-01-14 09:30");
  assert.equal(wallText(courtWallParts(null, "America/Vancouver", vancouver)), "");
  assert.equal(wallInput(courtWallParts(undefined, "America/Vancouver", vancouver)), "");
});
