import assert from "node:assert/strict";
import test from "node:test";
import { shortGap, stateCounts } from "./gapWords.ts";

test("a gap reads as one sentence, without the reminder after the dash", () => {
  assert.equal(shortGap("No supporting source recorded for P2 — a coverage gap, not proof it is false."), "No supporting source recorded for P2.");
  assert.equal(shortGap("EV-0090 p. 1 has no binder placement."), "EV-0090 p. 1 has no binder placement.");
});

test("the tabs count open, tasked and not pursued the way the server filters them", () => {
  const task = (status: string) => ({ task: { id: 1, status, status_label: "", priority: "", rationale: "", title: "" } });
  assert.deepEqual(stateCounts([{ task: null }, task("todo"), task("waiting"), task("done"), task("not_pursued")]),
    { open: 3, tasked: 2, not_pursued: 1, all: 5 });
});
