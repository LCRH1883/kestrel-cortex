import assert from "node:assert/strict";
import test from "node:test";
import { answers, directionWords, rowDetail, rowLine } from "./claimWords.ts";

const row = (supports: number, contradicts: number, context: number, event_count?: number) => ({
  evidence: { supports, contradicts, context }, event_count,
});

test("a row says how many passages it has; hovering says which way they go and its events", () => {
  assert.equal(rowLine(row(7, 2, 1, 4)), "10 passages");
  assert.equal(rowLine(row(1, 0, 0, 1)), "1 passage");
  assert.equal(rowLine(row(0, 0, 0)), "No evidence yet");
  assert.equal(rowDetail(row(7, 2, 1)), "7 for, 2 against, 1 context; no events linked");
});

test("each different answer shows once, with everyone who gave it", () => {
  const positions = [
    { party_id: 1, party: "Lee", stance: "alleges" as const },
    { party_id: 2, party: "Northgate", stance: "denies" as const },
    { party_id: 3, party: "Westshore", stance: "denies" as const },
    { party_id: 4, party: "Cole", stance: "partly" as const },
  ];
  assert.deepEqual(answers({ status: "open", positions }), [
    { stance: "denies", who: ["Northgate", "Westshore"] },
    { stance: "partly", who: ["Cole"] },
  ]);
  assert.deepEqual(answers({ status: "agreed", positions }), [{ stance: "admits", who: [] }]);
});

test("passages help or hurt only on a claim our side brings", () => {
  assert.equal(directionWords("ours").supports, "Helps you");
  assert.equal(directionWords("opposing").supports, "Supports the claim");
  assert.equal(directionWords(undefined).contradicts, "Contradicts the claim");
});
