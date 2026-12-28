import assert from "node:assert/strict";
import { test } from "node:test";
import { caseLetters, proceedingShort } from "./proceedingName.ts";

const party = (name: string, short_name: string, order: number) => ({ name, short_name, order, side: "neutral" as const });
const base = { code: "C1", label: "", title: "", court_file_number: "" };

test("the sidebar name: the label, else the parties' short names, else the title", () => {
  const title = "Jordan Lee v. Northgate Property Holdings Ltd.";
  const parties = [party("Jordan Lee", "Lee", 0), party("Northgate Property Holdings Ltd.", "Northgate", 1)];
  assert.equal(proceedingShort({ ...base, title, parties }), "Lee v. Northgate");
  assert.equal(proceedingShort({ ...base, title, parties: [parties[0]] }), "Lee v. Northgate Property Holdings Ltd.");
  assert.equal(proceedingShort({ ...base, label: "Balcony dispute", title, parties }), "Balcony dispute");
  assert.equal(proceedingShort({ ...base, title: "Re Sample Estate", parties }), "Re Sample Estate");
  assert.equal(proceedingShort(base), "C1");
});

test("the case's letters", () => {
  assert.equal(caseLetters("Lee v. Northgate"), "LN");
  assert.equal(caseLetters("Acme dispute"), "AD");
  assert.equal(caseLetters("C1"), "C");
  assert.equal(caseLetters("이정훈 v. Northgate"), "이N");
  assert.equal(caseLetters("—"), "?");
});
