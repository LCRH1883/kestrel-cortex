import assert from "node:assert/strict";
import { test } from "node:test";
import { createdRecordUrl } from "./createdRecordLink.ts";
import { listOrderView } from "./listOrder.ts";

test("evidence rows show label and title, events their wording, withheld rows neither", () => {
  const files = listOrderView({ list: "evidence", missing: 1, rows: [
    { id: "EV-0002", title: "Letter", date: "2026-03-01" }, { id: "EV-0001", withheld: true },
  ] });
  assert.equal(files.list, "Evidence");
  assert.deepEqual(files.rows.map((r) => r.name), ["EV-0002 Letter", "A document you cannot open here"]);
  assert.equal(files.rows[0].date, "2026-03-01");
  assert.equal(files.missing, 1);
  const events = listOrderView({ list: "chronology", rows: [{ id: "event:3", title: "Crane hired", date: "10 Mar 2026" }] });
  assert.deepEqual(events.rows.map((r) => r.name), ["Crane hired"]);
  assert.deepEqual(listOrderView(null).rows, []);
});

test("an accepted order links to the view it made", () => {
  const url = (list: string) => createdRecordUrl("C 1", "documents.SavedEvidenceView", 7, { list });
  assert.equal(url("chronology"), "/c/C%201/chronology?saved=7");
  assert.equal(url("evidence"), "/c/C%201/evidence?view=all&sort=custom&saved=7");
  assert.equal(createdRecordUrl("C1", "documents.SavedEvidenceView", "", { list: "evidence" }), null);
});
