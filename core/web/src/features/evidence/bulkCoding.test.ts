import assert from "node:assert/strict";
import test from "node:test";
import { outcomeText, undoSteps, type Outcome } from "./bulkCoding.ts";

test("the outcome names what changed, what already matched and what the case cannot show", () => {
  const out = outcomeText({ changed: ["EV-1", "EV-2"], unchanged: ["EV-3"], missing: ["EV-9"] }, { add_tag: "Invoices" });
  assert.equal(out.level, "warning");
  assert.equal(out.text, "2 items tagged “Invoices”. 1 item already had it. Unavailable in this case — EV-9.");
  assert.equal(outcomeText({ changed: [], unchanged: ["EV-1"], missing: [] }, { remove_tag: "X" }).text,
    "1 item already without it.");
  assert.equal(outcomeText({ changed: ["EV-1"], unchanged: [], missing: [] }, { relevance: "not_relevant" }).text,
    "1 item marked not relevant.");
});

test("undo touches only the changed items and restores each earlier state the server reported", () => {
  const result = { changed: ["EV-1", "EV-2", "EV-3"], unchanged: ["EV-4"], missing: [] };
  assert.deepEqual(undoSteps(result, { add_tag: "Site" }),
    [{ labels: ["EV-1", "EV-2", "EV-3"], change: { remove_tag: "Site" } }]);
  const scopes: Outcome["scopes"] = { "EV-1": ["everywhere"], "EV-2": ["case"], "EV-3": ["case", "everywhere"] };
  assert.deepEqual(undoSteps({ ...result, scopes }, { remove_tag: "Site" }), [
    { labels: ["EV-1", "EV-3"], change: { add_tag: "Site" } },
    { labels: ["EV-2", "EV-3"], change: { add_tag: "Site", case_only: true } },
  ]);
  const before = { "EV-1": "not_relevant", "EV-2": "unreviewed", "EV-3": "unreviewed" };
  assert.deepEqual(undoSteps({ ...result, before }, { relevance: "relevant" }), [
    { labels: ["EV-1"], change: { relevance: "not_relevant" } },
    { labels: ["EV-2", "EV-3"], change: { relevance: "unreviewed" } },
  ]);
  assert.deepEqual(undoSteps({ changed: [], unchanged: ["EV-1"], missing: [] }, { add_tag: "Site" }), []);
});

test("without the server's earlier state there is no undo, never a guess", () => {
  const result = { changed: ["EV-1", "EV-2"], unchanged: [], missing: [] };
  assert.deepEqual(undoSteps(result, { relevance: "relevant" }), []);
  assert.deepEqual(undoSteps({ ...result, before: { "EV-1": "relevant" } }, { relevance: "not_relevant" }), []);
  assert.deepEqual(undoSteps(result, { remove_tag: "Site" }), []);
});
