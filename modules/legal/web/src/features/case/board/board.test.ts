import assert from "node:assert/strict";
import test from "node:test";
import { boardLanes, casesInTab, reorderStages, stageMark, stageTabs, type CaseStage } from "./board.ts";

const stages: CaseStage[] = [
  { id: 3, name: "Discovery", position: 3, hidden: false },
  { id: 1, name: "Intake", position: 1, hidden: false },
  { id: 2, name: "Examinations", position: 2, hidden: true },
];

test("lanes follow stage order, hidden stages have no lane and their cases show under No stage", () => {
  const cases = [
    { code: "A", stage: 1 },
    { code: "B", stage: 2 },
    { code: "C", stage: null },
    { code: "D", stage: 3 },
    { code: "E", stage: 99 },
  ];
  const lanes = boardLanes(cases, stages);
  assert.deepEqual(lanes.map((l) => [l.name, l.cases.map((c) => c.code)]), [
    ["No stage", ["B", "C", "E"]],
    ["Intake", ["A"]],
    ["Discovery", ["D"]],
  ]);
  assert.equal(lanes[0].stageId, null);
});

test("customise stages moves one stage one place", () => {
  assert.deepEqual(reorderStages(stages, 3, -1), [1, 3, 2]);
  assert.deepEqual(reorderStages(stages, 1, -1), [1, 2, 3]);
});

test("stage tabs follow the Board's lane order: No stage, the stages, then All, with counts", () => {
  const cases = [{ stage: 1 }, { stage: 1 }, { stage: 2 }, { stage: null }, { stage: 3 }];
  assert.deepEqual(stageTabs(cases, stages), [
    { key: "all", label: "All", count: 5 },
    { key: "1", label: "Intake", count: 2 },
    { key: "3", label: "Discovery", count: 1 },
    { key: "none", label: "No stage", count: 2 },
  ]);
});

test("a tab shows its lane's cases; an unknown or hidden stage tab shows all", () => {
  const cases = [{ stage: 1 }, { stage: 2 }, { stage: null }];
  assert.deepEqual(casesInTab(cases, stages, "1"), [{ stage: 1 }]);
  assert.deepEqual(casesInTab(cases, stages, "none"), [{ stage: 2 }, { stage: null }]);
  assert.equal(casesInTab(cases, stages, "2").length, 3);
  assert.equal(casesInTab(cases, stages, "all").length, 3);
});

test("a stage someone named gets a plain ring; the first four have their own mark", () => {
  assert.equal(stageMark("Waiting").tone, "warn");
  assert.deepEqual(stageMark("Discovery"), { mark: "m-ring", tone: "neutral" });
});
