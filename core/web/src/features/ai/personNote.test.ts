import assert from "node:assert/strict";
import test from "node:test";
import { createdRecordUrl } from "./createdRecordLink.ts";
import { createdRecordText } from "./decisionWords.ts";
import { personNotePayload, personNoteView } from "./personNote.ts";

const payload = { why: "Alex says so.", yours: "Mine.", sentences: [], person_id: 4 };

test("the words that were on screen go back with the text, edited or not", () => {
  assert.deepEqual(personNoteView(payload), { why: "Alex says so.", yours: "Mine." });
  assert.deepEqual(personNotePayload(payload), { why: "Alex says so.", yours: "Mine." });
  assert.deepEqual(personNotePayload(payload, { why: "Shorter." }), { why: "Shorter.", yours: "Mine." });
  assert.deepEqual(personNoteView({}), { why: "", yours: "" });
});

test("an accepted one opens the person", () => {
  assert.equal(createdRecordUrl("a b", "people.CasePersonNote", "4", { label: "Alex" }), "/c/a%20b/people?person=4");
  assert.equal(createdRecordUrl("a", "people.CasePersonNote", "", {}), null);
  assert.equal(createdRecordText("people.CasePersonNote", "4", { label: "Alex" }), "Why they matter: Alex");
});
