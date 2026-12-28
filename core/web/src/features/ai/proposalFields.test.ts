import assert from "node:assert/strict";
import { test } from "node:test";
import { addedRows, fieldLabel, isIdField } from "./proposalFields.ts";

test("what accepting adds is in plain words and names no ids", () => {
  const event = { date_start: "2024-01-15", anchor_uuid: "01a2-77", description: "Crew left" };
  assert.deepEqual(addedRows(event, "Crew left the site").map((r) => [r.label, r.text]), [["Date", "2024-01-15"], ["Description", "Crew left"]]);
  const position = { claim_local_id: "A12", party_id: 4, party_name: "Kim", stance: "no_knowledge", text: "Not known" };
  assert.deepEqual(addedRows(position, "").map((r) => [r.label, r.text]),
    [["Claim", "A12"], ["Party", "Kim"], ["Answer", "Outside knowledge"], ["Text", "Not known"]]);
});

test("empty fields are left out, but a missing date is said", () => {
  const rows = addedRows({ title: "Late", summary: "", local_id: "", topic_tags: [], due_date: null, priority: "normal" }, "Late");
  assert.deepEqual(rows.map((r) => [r.label, r.text]), [["Due date", "No date"], ["Priority", "Normal"]]);
});

test("a title that differs from the heading is kept, and words a person wrote are not changed", () => {
  assert.deepEqual(addedRows({ title: "late", from: "corr_1" }, "Late").map((r) => r.text), ["late", "corr_1"]);
});

test("ids are known by their name; a claim's number is not one", () => {
  assert.deepEqual(["anchor_id", "anchor_uuid", "anchor_ids", "id", "party_id"].map(isIdField), [true, true, true, true, true]);
  assert.deepEqual(["claim_local_id", "local_id", "paid", "text"].map(isIdField), [false, false, false, false]);
  assert.equal(fieldLabel("some_field"), "Some field");
});
