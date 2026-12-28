import assert from "node:assert/strict";
import { it } from "node:test";
import { proceedingDestination } from "./proceedingDestination.ts";

it("keeps the section and strips case-specific records and selections", () => {
  for (const section of ["claims", "applications", "evidence-emails", "chats", "drafts", "documents", "analysis/incidents"]) {
    assert.equal(proceedingDestination("B", `/c/A/${section}/123`, "?item=234"), `/c/B/${section}`);
  }
  assert.equal(proceedingDestination("B", "/c/A/chats/timeline", "?item=1"), "/c/B/chats/timeline");
  assert.equal(proceedingDestination("B", "/c/A/read/EV-1", ""), "/c/B/evidence");
  assert.equal(proceedingDestination("B", "/settings", ""), "/c/B");
});

it("keeps the search query and mode and resets pagination", () => {
  assert.equal(proceedingDestination("B", "/c/A/search", "?q=demo&mode=all&page=3"), "/c/B/search?q=demo&mode=all");
});

it("clears statement review and evidence locations when changing cases", () => {
  const runs = "/c/A/analysis/documents";
  for (const params of [
    "?job=123&source=4&row=42&cursor=20",
    "?view=accepted&version=3&before=32",
    "?view=names&job=123&group=s12345678&row=9",
  ]) {
    assert.equal(proceedingDestination("B", runs, params), "/c/B/analysis/documents");
  }
  assert.equal(proceedingDestination("B", "/c/A/read/EV-1", "?v=2&row=18&cell=D4"), "/c/B/evidence");
  assert.equal(proceedingDestination("B", "/c/A/evidence/EV-1", "?related=EV-2&tab=preview"), "/c/B/evidence");
});
