import assert from "node:assert/strict";
import { test } from "node:test";
import {
  byStatus,
  citationWords,
  kindCounts,
  madeBy,
  parseSource,
  parseView,
  shortRun,
  sourceCounts,
  VIEWS,
  visibleRows,
  type SuggestionRow,
} from "./suggestionWords.ts";

const row = (over: Partial<SuggestionRow>): SuggestionRow => ({
  key: "proposal:1",
  source: "proposal",
  source_label: "AI proposal",
  id: 1,
  title: "Breach of contract",
  kind_label: "Claim",
  status: "suggested",
  status_note: "",
  summary: "",
  created_at: "2026-12-16T10:00:00Z",
  by: "Local · m1",
  open: "/c/C1/suggestions?show=all&sel=proposal:1",
  ...over,
});

test("one set of words: waiting first, then done", () => {
  assert.equal(VIEWS[0], "suggested");
  assert.equal(VIEWS.at(-1), "all");
  assert.equal(parseView(null), "suggested");
  assert.equal(parseView("out_of_date"), "out_of_date");
  assert.equal(parseView("pending"), "suggested");
  assert.equal(parseSource("law"), "law");
  assert.equal(parseSource("x"), undefined);
});

test("rows can be narrowed to one source, with counts per source", () => {
  const rows = [row({}), row({ key: "law:2", source: "law" }), row({ key: "law:3", source: "law" })];
  assert.deepEqual(sourceCounts(rows), { proposal: 1, snippet: 0, analysis: 0, law: 2 });
  assert.equal(visibleRows(rows, "law").length, 2);
  assert.equal(visibleRows(rows, undefined).length, 3);
});

test("rows can be narrowed to one agent run and one kind, together with a source", () => {
  const rows = [
    row({ run: "run-aaaa1111bbbb2222" }),
    row({ key: "proposal:2", kind_label: "Event", run: "run-aaaa1111bbbb2222" }),
    row({ key: "proposal:3", kind_label: "Event", run: "" }),
    row({ key: "snippet:4", source: "snippet", source_label: "Passage", kind_label: "Quote", run: "run-aaaa1111bbbb2222" }),
    row({ key: "law:5", source: "law", source_label: "Case law", kind_label: "Case law" }),
  ];
  const run = "run-aaaa1111bbbb2222";
  assert.deepEqual(visibleRows(rows, undefined, { run }).map((r) => r.key), ["proposal:1", "proposal:2", "snippet:4"]);
  assert.deepEqual(visibleRows(rows, "proposal", { run }).map((r) => r.key), ["proposal:1", "proposal:2"]);
  assert.deepEqual(visibleRows(rows, undefined, { kind: "Event" }).map((r) => r.key), ["proposal:2", "proposal:3"]);
  assert.deepEqual(visibleRows(rows, "proposal", { run, kind: "Event" }).map((r) => r.key), ["proposal:2"]);
  assert.equal(visibleRows(rows, undefined, { run: null, kind: null }).length, 5);
  assert.equal(shortRun(run), "run-aaaa1111");
  assert.equal(shortRun("r1"), "r1");
});

test("kinds are counted, most first, and a chosen kind with no rows stays listed", () => {
  const rows = [
    row({}),
    row({ key: "proposal:2", kind_label: "Event" }),
    row({ key: "proposal:3", kind_label: "Event" }),
    row({ key: "law:4", source: "law", kind_label: "Case law" }),
    row({ key: "x:5", kind_label: "" }),
  ];
  assert.deepEqual(kindCounts(rows), [
    { kind: "Event", count: 2 },
    { kind: "Case law", count: 1 },
    { kind: "Claim", count: 1 },
  ]);
  assert.deepEqual(kindCounts([], "Quote"), [{ kind: "Quote", count: 0 }]);
  assert.equal(kindCounts(rows, "Event").length, 3);
});

test("Everything groups the rows by status, waiting first", () => {
  const rows = [row({ key: "a", status: "rejected" }), row({ key: "b" }), row({ key: "c", status: "rejected" })];
  assert.deepEqual(byStatus(rows).map((g) => [g.status, g.rows.length]), [["suggested", 1], ["rejected", 2]]);
});

test("a row says who made it and what its citations came to", () => {
  assert.equal(madeBy(row({})), "ai");
  assert.equal(madeBy(row({ source: "analysis", by: "Rule: shared passage" })), "rule");
  assert.equal(madeBy(row({ source: "analysis", by: "AI: local (run 1)" })), "ai");
  assert.equal(madeBy(row({ source: "analysis", by: "Imported" })), "hand");
  // An evidence link says which of the two made it; its "by" is empty either way.
  assert.equal(madeBy(row({ source_label: "Evidence link", by: "", made_by: "rule" })), "rule");
  assert.equal(madeBy(row({ source_label: "Evidence link", by: "", made_by: "ai" })), "ai");
  assert.equal(citationWords(row({})), null);
  assert.deepEqual(citationWords(row({ problems: 0 })), { words: "All citations found", ok: true });
  assert.deepEqual(citationWords(row({ problems: 1 })), { words: "1 citation problem", ok: false });
});
