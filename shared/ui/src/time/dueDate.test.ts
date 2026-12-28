import assert from "node:assert/strict";
import { test } from "node:test";
import { daysBetween, dueWords } from "./dueDate.ts";

const today = "2026-12-25";

test("a date ahead, today and gone by", () => {
  assert.deepEqual(dueWords({ due: "2027-01-08", today }), { when: "ahead", text: "in 14 days" });
  assert.deepEqual(dueWords({ due: "2026-12-26", today }), { when: "ahead", text: "in 1 day" });
  assert.deepEqual(dueWords({ due: today, today }), { when: "today", text: "today" });
  assert.deepEqual(dueWords({ due: "2026-12-11", today }), { when: "passed", text: "Overdue by 14 days" });
  assert.equal(dueWords({ due: "2026-12-24", today }).text, "Overdue by 1 day");
  assert.deepEqual(dueWords({ due: null, today }), { when: "none", text: "" });
});

test("the words for a date gone by can be the caller's own", () => {
  const passed = (_days: number, due: string) => `Reply date passed ${due}`;
  assert.equal(dueWords({ due: "2026-12-11", today, passed }).text, "Reply date passed 2026-12-11");
  assert.equal(dueWords({ due: "2027-01-08", today, passed }).text, "in 14 days");
});

test("done says so, and how late only when both days are known", () => {
  assert.equal(dueWords({ due: "2025-07-15", doneOn: "2025-07-12", today }).text, "Done");
  assert.equal(dueWords({ due: "2025-07-15", doneOn: "2025-07-18", today }).text, "Done 3 days late");
  assert.equal(dueWords({ due: "2025-07-15", done: true, today }).text, "Done");
  assert.equal(dueWords({ due: null, doneOn: "2025-07-18", today }).text, "Done");
});

test("days are counted across a clock change and a leap day", () => {
  assert.equal(daysBetween("2026-03-01", "2026-03-31"), 30);
  assert.equal(daysBetween("2028-02-28", "2028-03-01"), 2);
  assert.equal(daysBetween("2026-12-25", "2026-12-24"), -1);
});
