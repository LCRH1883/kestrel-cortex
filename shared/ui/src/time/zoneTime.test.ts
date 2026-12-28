// Run: node --test shared/ui/src/time/zoneTime.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  DATE_STYLES,
  currentDateStyle,
  formatDate,
  formatDateTime,
  formatTime,
  isDateStyle,
  setDateStyle,
  setZoneRules,
  styleDate,
  zoneDate,
  zoneName,
} from "./zoneTime.ts";

// The server's Vancouver rules: PDT from 2026-03-08 10:00 UTC, never back to PST.
const MAR_8_2026 = Date.UTC(2026, 2, 8, 10);
const NOV_2_2025 = Date.UTC(2025, 10, 2, 9);

const FIRST_STYLE = currentDateStyle();
setDateStyle("YYYY-MM-DD"); // most checks below read easiest in this style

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

  it("knows the zone's name only while its rules are loaded", () => {
    setZoneRules([[0, -420]], "America/Vancouver");
    assert.equal(zoneName(), "America/Vancouver");
    setZoneRules(null, "America/Vancouver");
    assert.equal(zoneName(), null);
  });
});

describe("date style", () => {
  const instant = "2026-12-07T11:11:15Z"; // 04:11 in the app's zone (UTC−7)
  const cases = [
    ["YYYY-MM-DD", "2026-12-07", "2026-12-07 04:11", "2025-01-10"],
    ["DD/MM/YYYY", "07/12/2026", "07/12/2026 04:11", "10/01/2025"],
    ["MM/DD/YYYY", "12/07/2026", "12/07/2026 04:11", "01/10/2025"],
    ["D MMM YYYY", "7 Dec 2026", "7 Dec 2026, 04:11", "10 Jan 2025"],
  ] as const;
  for (const [style, date, dateTime, plain] of cases) {
    it(`shows dates as ${style}`, () => {
      setZoneRules([[0, -420]]);
      setDateStyle(style);
      try {
        assert.equal(currentDateStyle(), style);
        assert.equal(formatDate(instant), date);
        assert.equal(formatDateTime(instant), dateTime);
        assert.equal(formatDate("2025-01-10"), plain); // a plain date keeps its day
        assert.equal(formatDateTime("2025-01-10"), plain);
        assert.equal(formatTime(instant), "04:11"); // times are unchanged
        assert.equal(formatDate(null, "—"), "—");
      } finally {
        setDateStyle("YYYY-MM-DD");
      }
    });
  }

  it("knows the styles and the default", () => {
    assert.equal(FIRST_STYLE, "D MMM YYYY");
    assert.deepEqual([...DATE_STYLES], ["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "D MMM YYYY"]);
    assert.ok(isDateStyle("D MMM YYYY") && !isDateStyle("YY/M/D") && !isDateStyle(undefined));
    assert.equal(styleDate(2026, 3, 5, "D MMM YYYY"), "5 Mar 2026");
  });
});

describe("zoneDate", () => {
  it("is always YYYY-MM-DD, whatever the date style", () => {
    setZoneRules([[0, -420]]);
    setDateStyle("D MMM YYYY");
    try {
      assert.equal(zoneDate("2026-12-08T05:30:00Z"), "2026-12-07");
      assert.equal(zoneDate("2025-01-10"), "2025-01-10");
    } finally {
      setDateStyle("YYYY-MM-DD");
    }
  });
});
