// Run: node --test shared/ui/src/time/zoneTime.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatDate, formatDateTime, formatTime, setZoneRules } from "./zoneTime.ts";

// The server's Vancouver rules: PDT from 2026-03-08 10:00 UTC, never back to PST.
const MAR_8_2026 = Date.UTC(2026, 2, 8, 10);
const NOV_2_2025 = Date.UTC(2025, 10, 2, 9);

describe("zoneTime", () => {
  it("uses the server's offsets, not the browser's", () => {
    setZoneRules([
      [0, -480],
      [NOV_2_2025 - 1000, -420],
      [NOV_2_2025, -480],
      [MAR_8_2026, -420],
    ]);
    // A December 2026 instant: the server says UTC−7 (an older browser would say −8).
    assert.equal(formatDateTime("2026-12-07T11:11:15+00:00"), "2026-12-07 04:11");
    assert.equal(formatDateTime("2026-12-07T11:11:15Z", { seconds: true }), "2026-12-07 04:11:15");
    assert.equal(formatTime("2026-12-07T04:11:00-07:00"), "04:11");
    // Before the change, winter is still UTC−8.
    assert.equal(formatDateTime("2026-01-15T20:00:00Z"), "2026-01-15 12:00");
    // Late evening local is the next day in UTC: the date follows the zone.
    assert.equal(formatDate("2026-12-08T05:30:00Z"), "2026-12-07");
  });

  it("leaves plain dates and empty values alone", () => {
    assert.equal(formatDate("2025-01-10"), "2025-01-10");
    assert.equal(formatDateTime("2025-01-10"), "2025-01-10");
    assert.equal(formatDateTime(null, { fallback: "—" }), "—");
    assert.equal(formatDate("not a date", "?"), "?");
  });
});
