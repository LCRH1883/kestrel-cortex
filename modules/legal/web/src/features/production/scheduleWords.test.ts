import assert from "node:assert/strict";
import { test } from "node:test";
import type { ScheduleDetail, ScheduleRow, ScheduleSummary } from "./types.ts";
import { approveWords, dateWords, rowStatus, scheduleControls, versionLine } from "./scheduleWords.ts";

const row = (over: Partial<ScheduleRow> = {}): ScheduleRow => ({
  id: 1, doc_number: 1, doc_date: "2024-02-03", date_editable: false, description: "Letter to counsel",
  grounds: "Solicitor-client privilege", listed_on: null, state: "ready", label: "EV-0001", version: null,
  assessment: { state_label: "Privilege claimed", grounds: "Solicitor-client privilege", applies_to: "Every version in this case",
    description: "Letter to counsel", reviewed_at: "2026-12-20", reviewer: "admin" },
  ...over,
});

const summary = (over: Partial<ScheduleSummary> = {}): ScheduleSummary => ({
  id: 1, number: 1, status: "draft", status_label: "Draft", approved: false, approved_at: null, approved_by: null,
  snapshot_sha256: "", row_count: 1, created_at: "2026-12-20", ...over,
});

const detail = (over: Partial<ScheduleDetail> = {}): ScheduleDetail => ({ ...summary(), rows: [row()], problems: [], ...over });

test("a row's status is said in words", () => {
  assert.deepEqual(rowStatus(row(), false), { state: "ready", text: "Ready" });
  assert.deepEqual(rowStatus(row({ doc_date: null }), false), { state: "ready", text: "Ready (no date)" });
  assert.deepEqual(rowStatus(row({ state: "description_needed" }), false), { state: "description_needed", text: "Description needed" });
  assert.deepEqual(rowStatus(row({ state: "claim_changed" }), false), { state: "claim_changed", text: "Claim changed" });
  assert.deepEqual(rowStatus(row({ state: "description_needed" }), true), { state: "listed", text: "Listed" });
  assert.equal(dateWords(null), "Undated");
  assert.equal(dateWords("2024-02-03"), "3 Feb 2024");
});

test("the toolbar says why a control can't be used", () => {
  const empty = scheduleControls(undefined, []);
  assert.ok(empty.approve.disabled && empty.word.disabled && empty.pdf.disabled);
  assert.equal(empty.newVersion.disabled, false);
  const draft = scheduleControls(detail(), [summary()]);
  assert.deepEqual([draft.approve.disabled, draft.word.disabled, draft.pdf.disabled, draft.newVersion.disabled],
    [false, true, true, true]);
  assert.match(draft.word.reason ?? "", /Approve this version first/);
  assert.match(draft.newVersion.reason ?? "", /Version 1 is still a draft/);
  const blocked = scheduleControls(detail({ problems: [{ code: "description_needed", row_id: 1, message: "x" }] }), [summary()]);
  assert.equal(blocked.approve.reason, "Fix the 1 problem first.");
  const approved = scheduleControls(detail({ approved: true, status: "approved" }), [summary({ approved: true, status: "approved" })]);
  assert.deepEqual([approved.approve.disabled, approved.word.disabled, approved.pdf.disabled, approved.newVersion.disabled],
    [true, false, false, false]);
});

test("approval and version lines are plain words", () => {
  const w = approveWords(detail({ rows: [row(), row({ id: 2 })] }));
  assert.equal(w.title, "Approve version 1 of the privilege list?");
  assert.equal(w.body[0], "The list has 2 documents.");
  assert.ok(w.body.some((l) => l.includes("never changes")) && w.body.some((l) => l.includes("not filed or served")));
  assert.equal(w.tick, "I have checked this list");
  assert.equal(approveWords(detail({ rows: [] })).body[0], "The list has no documents.");
  assert.equal(versionLine(summary()), "Version 1 · draft · 1 document");
  assert.equal(versionLine(summary({ approved: true, number: 2, row_count: 3 })), "Version 2 · approved · 3 documents");
});
