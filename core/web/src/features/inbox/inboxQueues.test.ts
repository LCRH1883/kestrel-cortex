import assert from "node:assert/strict";
import { test } from "node:test";
import { decisionsFor, inboxKey, inboxPage, mayHaveMoreRows, visibleChecks, QUEUE_TABS, QUEUE_WORDS, queueCount, stepIndex } from "./inboxQueues.ts";

test("the tabs hold every queue once, waiting work first", () => {
  assert.equal(new Set(QUEUE_TABS).size, QUEUE_TABS.length);
  assert.deepEqual([...QUEUE_TABS].sort(), Object.keys(QUEUE_WORDS).sort());
  assert.deepEqual(QUEUE_TABS.slice(0, 2).map((q) => QUEUE_WORDS[q]), ["To sort", "Started"]);
  assert.equal(QUEUE_WORDS.failed, "Could not be read");
});

test("queue counts come from the per-status counts", () => {
  const counts = { unreviewed: 4, in_review: 1, classified: 10, deferred: 2, out_of_scope: 0 };
  assert.equal(queueCount("unreviewed", counts, 3), 4);
  assert.equal(queueCount("all", counts, 3), 17);
  assert.equal(queueCount("failed", counts, 3), 3);
  assert.equal(queueCount("deferred", undefined, 3), undefined);
  assert.equal(queueCount("in_review", {}, 0), 0);
});

test("keys: J/K and arrows move, S/N/U decide, nothing while typing or with a modifier", () => {
  assert.deepEqual(inboxKey({ key: "j" }, false), { kind: "move", step: 1 });
  assert.deepEqual(inboxKey({ key: "ArrowUp" }, false), { kind: "move", step: -1 });
  assert.deepEqual(inboxKey({ key: "S" }, false), { kind: "decide", status: "deferred" });
  assert.deepEqual(inboxKey({ key: "n" }, false), { kind: "decide", status: "out_of_scope" });
  assert.equal(inboxKey({ key: "s" }, true), null);
  assert.equal(inboxKey({ key: "k", metaKey: true }, false), null);
  assert.equal(inboxKey({ key: "x" }, false), null);
});

test("an item is never offered the status it already has", () => {
  assert.deepEqual(decisionsFor("deferred").map((d) => d.label), ["Not needed", "Back to To sort"]);
  assert.deepEqual(decisionsFor("unreviewed").map((d) => d.label), ["Set aside", "Not needed"]);
});

test("moving through the list stops at its ends", () => {
  assert.equal(stepIndex(3, -1, 1), 0);
  assert.equal(stepIndex(3, 2, 1), 2);
  assert.equal(stepIndex(3, 0, -1), 0);
  assert.equal(stepIndex(0, -1, 1), -1);
});

test("open row follows inbox page boundaries, missing selections start on page one", () => {
  assert.deepEqual([-1, 0, 99, 100, 199, 200, 999].map(inboxPage), [1, 1, 1, 2, 2, 3, 10]);
});

test("bulk decisions exclude filtered records and retain marks across pages", () => {
  const rows = Array.from({ length: 105 }, (_, id) => ({ id }));
  assert.deepEqual(visibleChecks([104, 11, 200], rows), [104, 11]);
  assert.deepEqual(visibleChecks([1, 2], []), []);
});

test("deep links can still need a lookup when checks shrink a capped inbox page", () => {
  assert.equal(mayHaveMoreRows(1000, []), true);
  assert.equal(mayHaveMoreRows(999, ["no_case"]), false);
  assert.equal(mayHaveMoreRows(0, ["duplicates"]), true);
  assert.equal(mayHaveMoreRows(50, ["needs_privilege_review"]), true);
});
