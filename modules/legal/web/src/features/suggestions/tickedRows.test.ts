import assert from "node:assert/strict";
import { test } from "node:test";
import { acceptItems, acceptResult, allTicked, MOST, tickable, tickAll, tickedRows } from "./tickedRows.ts";
import type { SuggestionRow } from "./suggestionWords.ts";

const row = (key: string, over: Partial<SuggestionRow> = {}): SuggestionRow => ({
  key, source: "proposal", source_label: "AI proposal", id: 1, title: `Title ${key}`, kind_label: "Task",
  status: "suggested", status_note: "", summary: "", created_at: "2026-12-24T10:00:00Z", by: "", open: "/", can_tick: true, ...over,
});

test("only the rows the server allows can be ticked", () => {
  const rows = [row("proposal:1"), row("proposal:2", { can_tick: false }), row("law:3", { can_tick: undefined })];
  assert.deepEqual(tickable(rows).map((r) => r.key), ["proposal:1"]);
  assert.deepEqual([...tickAll(rows, true)], ["proposal:1"]);
  assert.equal(tickAll(rows, false).size, 0);
});

test("a ticked row that a filter hides is not accepted", () => {
  const ticked = new Set(["proposal:1", "proposal:2"]);
  assert.deepEqual(tickedRows([row("proposal:2")], ticked).map((r) => r.key), ["proposal:2"]);
});

test("never more at once than the server takes", () => {
  const rows = Array.from({ length: MOST + 5 }, (_, i) => row(`proposal:${i + 1}`));
  assert.equal(tickAll(rows, true).size, MOST);
  assert.equal(tickedRows(rows, new Set(rows.map((r) => r.key))).length, MOST);
});

test("a passage is accepted only as it was shown", () => {
  assert.deepEqual(acceptItems([row("proposal:1"), row("snippet:4", { source: "snippet", item: { revision: 3 } })]),
    [{ key: "proposal:1" }, { key: "snippet:4", revision: 3 }]);
});

const warned = { warnings: 1, notes: 0, codes: ["same_name"], ran: true };
const noted = { warnings: 0, notes: 1, codes: ["scan"], ran: true };

test("Select all leaves out a row with a warning, keeps one with a note, and keeps what was ticked by hand", () => {
  const rows = [row("proposal:1"), row("proposal:2", { checks: warned }), row("proposal:3", { checks: noted })];
  assert.deepEqual([...tickAll(rows, true)], ["proposal:1", "proposal:3"]);
  assert.deepEqual([...tickAll(rows, true, new Set(["proposal:2"]))].sort(), ["proposal:1", "proposal:2", "proposal:3"]);
  assert.deepEqual(tickedRows(rows, new Set(["proposal:2"])).map((r) => r.key), ["proposal:2"], "it can still be ticked by hand");
  assert.deepEqual(allTicked(rows, new Set(["proposal:1", "proposal:3"])),
    { checked: true, some: false, disabled: false, label: "Select all without warnings" });
  assert.deepEqual(allTicked(rows, new Set(["proposal:2"])),
    { checked: false, some: true, disabled: false, label: "Select all without warnings" });
  assert.equal(allTicked([rows[1]], new Set()).disabled, true);
  assert.equal(allTicked([rows[0]], new Set()).label, "Select all");
});

test("the server is told which things to check were shown", () => {
  assert.deepEqual(acceptItems([row("proposal:1", { checks: warned }), row("proposal:2")]),
    [{ key: "proposal:1", seen: ["same_name"] }, { key: "proposal:2" }]);
});

test("the outcome says what was not accepted and why", () => {
  const sent = [row("proposal:1"), row("proposal:2")];
  assert.deepEqual(acceptResult(sent, { accepted: ["proposal:1", "proposal:2"], refused: [] }), {
    text: "Accepted 2 suggestions.", refused: [],
  });
  assert.deepEqual(acceptResult(sent, { accepted: ["proposal:1"], refused: [{ key: "proposal:2", reason: "Gone." }] }), {
    text: "Accepted 1 suggestion. 1 suggestion could not be accepted.",
    refused: [{ key: "proposal:2", title: "Title proposal:2", reason: "Gone." }],
  });
});
