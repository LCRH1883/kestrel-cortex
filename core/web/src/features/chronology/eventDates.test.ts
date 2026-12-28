import test from "node:test";
import assert from "node:assert/strict";
import { setDateStyle, setZoneRules } from "@caseorg/ui/time/zoneTime.ts";
import { dateText, monthGroups } from "./eventDates.ts";

test("server labels read in the chosen date style", () => {
  setDateStyle("D MMM YYYY");
  assert.equal(dateText("March 12, 2024"), "12 Mar 2024");
  assert.equal(dateText("March 11, 2024 – March 15, 2024"), "11–15 Mar 2024");
  assert.equal(dateText("Between March 1, 2024 and March 9, 2024"), "Between 1 and 9 Mar 2024");
  assert.equal(dateText("March 30, 2024 – April 2, 2024"), "30 Mar – 2 Apr 2024");
  assert.equal(dateText("December 30, 2023 – January 2, 2024"), "30 Dec 2023 – 2 Jan 2024");
  assert.equal(dateText("March 2024"), "March 2024");
  assert.equal(dateText("Undated"), "Undated");
  assert.equal(dateText(null), "");
  setDateStyle("YYYY-MM-DD");
  assert.equal(dateText("March 11, 2024 – March 15, 2024"), "2024-03-11 – 2024-03-15");
  setDateStyle("D MMM YYYY");
});

test("a time zone is named only when it is not the app's", () => {
  setZoneRules([[0, -420]], "America/Vancouver");
  assert.equal(dateText("March 12, 2024, 14:05 (America/Vancouver)"), "12 Mar 2024, 14:05");
  assert.equal(dateText("March 12, 2024, 14:05 (Asia/Seoul)"), "12 Mar 2024, 14:05 (Asia/Seoul)");
  setZoneRules(null);
});

test("rows are grouped by month and missing months are named", () => {
  const row = (date_start: string | null, precision = "day") => ({ date_start, precision, dated: !!date_start });
  const groups = monthGroups([row("2024-03-01", "month"), row("2024-03-12"), row("2024-05-03"), row("2024-08-01"), row(null, "unknown")]);
  assert.deepEqual(groups.map((g) => [g.title, g.rows.length, g.gap]), [
    ["March 2024", 2, undefined], ["May 2024", 1, "Nothing recorded in April"],
    ["August 2024", 1, "Nothing recorded from June to July 2024"], ["No date", 1, undefined],
  ]);
  assert.equal(monthGroups([row("2024-01-01", "year")])[0].title, "2024, month not known");
  // Newest first: headings only, no gap notes.
  assert.deepEqual(monthGroups([row("2024-05-03"), row("2024-03-12")]).map((g) => g.gap), [undefined, undefined]);
});
