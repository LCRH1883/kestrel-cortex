import assert from "node:assert/strict";
import test from "node:test";
import { deadlineTarget, emailSelection, findDeadlinesWords, isItemLabel } from "./deadlineJobWords.ts";

test("an open email is the target; letters written here and nothing open mean the newest messages", () => {
  assert.equal(isItemLabel("COR-0016"), true);
  assert.equal(deadlineTarget("COR-0016"), "COR-0016");
  assert.equal(deadlineTarget("letter-12"), "newest");
  assert.equal(deadlineTarget(undefined), "newest");
  assert.equal(findDeadlinesWords("COR-0016"), "Find deadlines in COR-0016…");
  assert.equal(findDeadlinesWords("newest"), "Find deadlines in the newest emails and letters…");
});

test("the open email and its attachments are the selection", () => {
  assert.deepEqual(emailSelection("COR-0016", []), { labels: ["COR-0016"], title: "COR-0016" });
  assert.deepEqual(emailSelection("COR-0016", ["COR-0017", "COR-0017", "COR-0016"]), {
    labels: ["COR-0016", "COR-0017"],
    title: "COR-0016 and 1 attachment",
  });
  assert.equal(emailSelection("COR-0010", ["COR-0011", "COR-0012"]).title, "COR-0010 and 2 attachments");
});
