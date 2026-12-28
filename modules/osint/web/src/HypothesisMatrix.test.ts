import assert from "node:assert/strict";
import { test } from "node:test";
import { comparisonRows } from "./HypothesisMatrix.ts";
import type { Assessment } from "./hypothesisData";

function assessment(id: number, role: Assessment["role"], token = "current"): Assessment {
  return {
    finding_id: id, role, note: "", changed: false, previous_sources: [],
    finding: { id, token, title: "Notice", confidence: "medium", body: "New dates", rationale: "",
      review_date: null, citations: [], repeats: [] },
  };
}

test("shared findings line up without assigning unrelated findings to a competing explanation", () => {
  const rows = comparisonRows([
    { links: [assessment(3, "supports"), assessment(6, "qualifies")] },
    { links: [assessment(7, "supports"), assessment(3, "contradicts")] },
  ]);
  assert.deepEqual(rows?.map(row => [row.finding.id, ...row.assessments.map(a => a?.role)]), [
    [3, "supports", "contradicts"], [6, "qualifies", undefined], [7, undefined, "supports"],
  ]);
});

test("two versions of a finding cannot be compared as the same evidence", () => {
  assert.equal(comparisonRows([
    { links: [assessment(3, "supports", "old")] }, { links: [assessment(3, "qualifies")] },
  ]), null);
});
