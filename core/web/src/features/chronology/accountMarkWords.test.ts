import assert from "node:assert/strict";
import { test } from "node:test";
import { dateMarkWords, isDifference, MARK_HELP, markWords, type SideMarks } from "./accountMarkWords.ts";

const side = (m: Partial<SideMarks>): SideMarks =>
  ({ date: null, days_apart: null, hint: null, file: null, page: null, only: null, ...m });
const said = (m: Partial<SideMarks>) => {
  const w = markWords(side(m));
  return w && [w.label, w.detail, w.tone];
};

test("a different date says how far apart, and one day is never softened", () => {
  assert.deepEqual(said({ date: "different_date", days_apart: 1 }), ["Different date", "1 day apart", "warn"]);
  assert.deepEqual(said({ date: "different_date", days_apart: 14, page: "same_page" }), ["Different date", "14 days apart. Same page", "warn"]);
  assert.deepEqual(said({ date: "different_date", days_apart: 1, hint: "check_time_zone" }), ["Different date", "1 day apart. Check time zone", "warn"]);
  assert.deepEqual(said({ date: "different_date", days_apart: 3, file: "different_version" }), ["Different date", "3 days apart. Different file version", "warn"]);
  assert.deepEqual(said({ date: "different_time" }), ["Different time", "", "warn"]);
});

test("dates that can both be right are not a difference", () => {
  assert.deepEqual(said({ date: "less_exact" }), ["Less exact date", "These can both be right", "neutral"]);
  assert.deepEqual(said({ date: "less_exact", hint: "check_time_zone" }), ["Less exact date", "Check time zone", "neutral"]);
  assert.deepEqual(said({ date: "approximate" }), ["Approximate date", "", "neutral"]);
  assert.equal(isDifference(side({ date: "less_exact" })), false);
  assert.equal(isDifference(side({ date: "approximate", page: "same_page" })), false);
});

test("the file, the page and one side only", () => {
  assert.deepEqual(said({ date: "same_date", file: "different_version" }), ["Different file version", "Same date", "neutral"]);
  assert.deepEqual(said({ date: "same_date", page: "same_page" }), ["Same date", "Same page", "neutral"]);
  assert.deepEqual(said({ page: "shared_passage" }), ["Shared passage", "", "neutral"]);
  assert.deepEqual(said({ only: "left" }), ["Only here", "", "info"]);
  assert.equal(said({}), null);
  assert.ok(isDifference(side({ only: "right" })) && isDifference(side({ file: "different_version" })));
});

test("beside its event, an account with the event's own date or no date has no mark", () => {
  assert.equal(dateMarkWords({ mark: "same_date", days_apart: null, hint: null }), null);
  assert.equal(dateMarkWords({ mark: null, days_apart: null, hint: null }), null);
  assert.equal(dateMarkWords(undefined), null);
  assert.equal(dateMarkWords({ mark: "less_exact", days_apart: null, hint: null })?.label, "Less exact date");
});

test("every mark is explained", () => {
  for (const m of [side({ date: "different_date" }), side({ date: "different_time" }), side({ date: "less_exact" }), side({ date: "approximate" }),
    side({ date: "same_date" }), side({ file: "different_version" }), side({ page: "same_page" }), side({ page: "shared_passage" }), side({ only: "left" })]) {
    assert.ok(MARK_HELP.some((h) => h.label === markWords(m)!.label));
  }
});
