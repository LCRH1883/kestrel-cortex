// Run: node --test core/web/src/features/settings/restoreWords.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { hiddenMarks, kindLines, marksCounted, problems, stepStates, type RestorePlan } from "./restoreWords.ts";

const plan: RestorePlan = {
  id: "p", backup_id: 1, made_at: "2026-05-03T10:00:00Z", version: "1.0", kinds: [], shared: 10,
  marks: { counts: {}, named: [], hidden: 0, again: 0 }, erased: { cases: 0, items: 0, named: [] },
  unsent: null, sign_in_differs: false, files_away: 0, files_missing: 0,
};
const row = (model: string, only_now = 0, changed = 0, only_in_backup = 0) => ({ model, kind: model, only_now, changed, only_in_backup });

test("nothing to warn about gives no problems", () => {
  assert.deepEqual(problems(plan), []);
});

test("problems come in order of weight, each with its number", () => {
  const found = problems({
    ...plan, shared: 0, marks: { counts: { sealed: 1, not_for_court: 2 }, named: [], hidden: 0, again: 0 },
    erased: { cases: 1, items: 2, named: [] }, unsent: { count: 1 }, sign_in_differs: true, files_away: 1, files_missing: 1,
  });
  assert.deepEqual(found.map((p) => [p.key, p.count]), [
    ["other_data", 0], ["marks", 3], ["erased", 3], ["unsent", 1], ["files", 2], ["server", 0], ["sign_in", 0],
  ]);
  assert.equal(found[1].title, "2 “not for court” marks and 1 seal will be gone");
  assert.equal(found[2].title, "1 case and 2 evidence files erased for good will come back");
  assert.equal(found[3].title, "1 change was never sent to the office server");
  assert.equal(problems({ ...plan, unsent: { count: 500, more: true } })[0].title, "500 or more changes were never sent to the office server");
});

test("a paired computer with nothing unsent still hears that the server is not undone", () => {
  assert.deepEqual(problems({ ...plan, unsent: { count: 0 } }).map((p) => p.key), ["server"]);
});

test("kinds people know have a line; the smaller records share one", () => {
  const lines = kindLines([row("tasks.Task", 2), row("documents.EvidenceItem", 1, 0, 3), row("documents.Acquisition", 1), row("review.UseX", 0, 4)]);
  assert.deepEqual(lines, [
    { name: "Evidence", goes: 1, back: 0, comes: 3 },
    { name: "Tasks", goes: 2, back: 0, comes: 0 },
    { name: "Details that belong to these", goes: 1, back: 4, comes: 0 },
  ]);
});

test("marks and steps in words", () => {
  assert.equal(marksCounted({ restricted: 1 }), "1 access limit");
  assert.equal(hiddenMarks(0), "");
  assert.match(hiddenMarks(1), /^1 is not named/);
  assert.deepEqual(stepStates(""), ["now", "waiting", "waiting", "waiting"]);
  assert.deepEqual(stepStates("unpack"), ["done", "done", "now", "waiting"]);
  assert.deepEqual(stepStates("done"), ["done", "done", "done", "done"]);
});
