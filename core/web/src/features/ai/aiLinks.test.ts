import assert from "node:assert/strict";
import { test } from "node:test";
import { agentRunsUrl, oldAiUrl } from "./aiLinks.ts";

const old = (q: string) => oldAiUrl("C 1", new URLSearchParams(q));

test("the old AI screen's addresses lead to their new places", () => {
  assert.equal(old(""), "/c/C%201");
  assert.equal(old("tab=runs"), "/c/C%201/agents");
  assert.equal(old("tab=runs&prompt=Check%20%C2%B66"), "/c/C%201/agents?prompt=Check+%C2%B66");
  assert.equal(old("tab=proposals&run=r1"), "/c/C%201/suggestions?from=proposal");
  assert.equal(old("tab=review&snippet=12"), "/c/C%201/suggestions?show=all&sel=snippet:12");
  assert.equal(old("tab=review"), "/c/C%201/suggestions?from=snippet");
});

test("an agent run can be opened directly", () => {
  assert.equal(agentRunsUrl("C1", { run: "abc" }), "/c/C1/agents?run=abc");
  assert.equal(agentRunsUrl("C1"), "/c/C1/agents");
});
