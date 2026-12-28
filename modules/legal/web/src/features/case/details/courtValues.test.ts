import assert from "node:assert/strict";
import { test } from "node:test";
import { changedFields, type CourtValues } from "./courtValues.ts";

const saved: CourtValues = {
  label: "Test case", title: "A v. B", title_from_parties: false, court: "", registry: "", court_file_number: "", code: "C1", status: "active",
};

test("only real differences count as changes", () => {
  assert.equal(changedFields(saved, saved), 0);
  assert.equal(changedFields(saved, {}), 0);
  assert.equal(changedFields(saved, { ...saved, label: "Test case ", registry: "Vancouver", status: "stayed" }), 2);
});

test("a title built from the parties is one change, not two", () => {
  assert.equal(changedFields(saved, { ...saved, title: "", title_from_parties: true }), 1);
});
