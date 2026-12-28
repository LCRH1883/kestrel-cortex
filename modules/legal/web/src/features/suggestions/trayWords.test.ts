import assert from "node:assert/strict";
import { test } from "node:test";
import type { SuggestionRow } from "./suggestionWords.ts";
import { trayLine, trayQuoteStates, trayRows } from "./trayWords.ts";

const row = (key: string, over: Partial<SuggestionRow> = {}): SuggestionRow => ({
  key, source: "proposal", source_label: "AI proposal", id: 1, title: key, kind_label: "Claim", status: "suggested",
  status_note: "", summary: "", created_at: "2026-12-01T10:00:00Z", by: "", open: "/", ...over,
});

test("the tray shows the newest waiting rows and says how many more wait", () => {
  const rows = [
    row("a", { created_at: "2026-12-01T10:00:00Z" }),
    row("b", { created_at: "2026-12-03T10:00:00Z" }),
    row("c", { created_at: "2026-12-02T10:00:00Z" }),
    row("d", { status: "accepted" }),
  ];
  const { shown, more } = trayRows(rows, 2);
  assert.deepEqual(shown.map((r) => r.key), ["b", "c"]);
  assert.equal(more, 1);
});

test("quote states come from an AI proposal's sources only", () => {
  const p = row("p", { item: { citations: [{ quote_check: "matches" }, { quote_check: "not_found" }, {}] } });
  assert.deepEqual(trayQuoteStates(p), ["matches", "not_found"]);
  assert.deepEqual(trayQuoteStates(row("s", { source: "snippet", item: { citations: [{ quote_check: "matches" }] } })), []);
  assert.deepEqual(trayQuoteStates(row("n")), []);
});

test("two suggested dates with the same title are told apart by date and words", () => {
  const due = (summary: string) => row("d", { title: "Payment due", summary, item: { kind: "deadline" } });
  assert.notEqual(trayLine(due("3 May 2027 · “Pay the fee”")), trayLine(due("4 Jun 2027 · “Pay the rest”")));
  assert.equal(trayLine(row("c", { summary: "why", item: { kind: "claim" } })), "");
});
