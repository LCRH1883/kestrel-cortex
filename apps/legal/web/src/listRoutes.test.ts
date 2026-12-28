import assert from "node:assert/strict";
import test from "node:test";
import { listRoute } from "./listRoutes.ts";

test("list settings follow records within one case but stay separate across screens and cases", () => {
  const docs = listRoute("/c/A/documents");
  assert.equal(docs.scope, listRoute("/c/A").scope);
  assert.equal(docs.scope, listRoute("/c/A/documents/52").scope);
  assert.notEqual(docs.scope, listRoute("/c/B/documents").scope);
  assert.notEqual(docs.scope, listRoute("/c/A/tasks").scope);
  assert.equal(listRoute("/c/A/documents/52").base, false);
  assert.notEqual(listRoute("/c/A/analysis/gaps").scope, listRoute("/c/A/analysis/documents").scope);
});

test("only filter parameters are restored, including repeated party filters", () => {
  assert.equal(listRoute("/c/A/documents").pick("?party=4&add=1&party=6&place=1"), "party=4&party=6");
  assert.equal(listRoute("/c/A/evidence").pick("?sort=title&page=7&kind=pdf&tab=source"), "kind=pdf&sort=title");
  // The Files view tab is kept like the privilege choice (view).
  assert.equal(listRoute("/c/A/evidence").pick("?reading=part_read&undated=1&upload=4&view=all"),
    "view=all&reading=part_read&undated=1&upload=4");
  assert.equal(listRoute("/correspondence/inbox").pick("?message=3&pane=message&sort=-sent"), "sort=-sent");
});

test("court timeline and global people remember their own filters without restoring selections", () => {
  assert.equal(listRoute("/c/A/court-timeline").pick("?date=4&court_party=2&court_party=7&court_party_group=3"),
    "court_party=2&court_party=7&court_party_group=3");
  assert.equal(listRoute("/people").pick("?case=B&person=5&role=expert"), "case=B&role=expert");
  assert.equal(listRoute("/c/A/people").pick("?case=B&role=expert"), "role=expert");
});
