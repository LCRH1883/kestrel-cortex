import assert from "node:assert/strict";
import { test } from "node:test";
import { filterChoices, toggleChoice } from "./caseChoice.ts";

const options = [
  { value: "C1", text: "Smith v. Example Holdings" },
  { value: "C2", text: "Re Sample Estate" },
  { value: "C3", text: "Lee v. Harbour Owners" },
];

test("an empty filter shows every case", () => {
  assert.deepEqual(filterChoices(options, "  ", []), options);
});

test("the filter matches code or title, case ignored", () => {
  assert.deepEqual(filterChoices(options, "harbour", []).map((o) => o.value), ["C3"]);
  assert.deepEqual(filterChoices(options, "c2", []).map((o) => o.value), ["C2"]);
});

test("a chosen case stays in view while filtering", () => {
  assert.deepEqual(filterChoices(options, "harbour", ["C1"]).map((o) => o.value), ["C1", "C3"]);
});

test("ticking adds once and unticking removes", () => {
  assert.deepEqual(toggleChoice(["C1"], "C2", true, true), ["C1", "C2"]);
  assert.deepEqual(toggleChoice(["C1", "C2"], "C2", true, true), ["C1", "C2"]);
  assert.deepEqual(toggleChoice(["C1", "C2"], "C1", false, true), ["C2"]);
});

test("a single choice replaces the previous one", () => {
  assert.deepEqual(toggleChoice(["C1"], "C3", true, false), ["C3"]);
  assert.deepEqual(toggleChoice(["C3"], "C3", false, false), []);
});
