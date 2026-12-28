import assert from "node:assert/strict";
import { test } from "node:test";
import { countLine, pleadingHistoryUrl, readHistoryWhere, stepLines } from "./historyText.ts";
import type { HistoryStep } from "./historyTypes.ts";

const step = (over: Partial<HistoryStep>): HistoryStep => ({
  kind: "changed", kind_label: "Reworded", checked: true, from_version_number: 1, to_version_number: 2,
  to_date: "2024-03-05", from_paragraph_id: 1, from_locator: "¶ 4", to_paragraph_id: 2, to_locator: "¶ 3", ...over,
});

test("a history link keeps one place, the most exact one, and reads back", () => {
  assert.equal(pleadingHistoryUrl("C1", 7, { paragraph: 12, version: 3 }), "/c/C1/documents/7?history=1&paragraph=12");
  const back = (at: Parameters<typeof pleadingHistoryUrl>[2]) =>
    readHistoryWhere(new URLSearchParams(pleadingHistoryUrl("C1", 7, at).split("?")[1]));
  assert.equal(back({ version: 3 }).version, 3);
  assert.equal(back({ on: "2024-04-01" }).on, "2024-04-01");
  assert.equal(readHistoryWhere(new URLSearchParams("paragraph=x")).paragraph, undefined);
});

test("steps read as sentences, gather split pieces and say when nobody checked them", () => {
  assert.deepEqual(stepLines([
    step({ kind: "split" }), step({ kind: "split", to_locator: "¶ 4" }),
    step({ kind: "unchanged", to_version_number: 3 }),
    step({ kind: "removed", from_locator: "¶ 3", to_locator: null, to_version_number: 4, to_date: null }),
    step({ kind: "put_back", from_locator: "¶ 3", to_locator: "¶ 9", to_version_number: 5, to_date: null, checked: false }),
  ]), [
    "v2 (5 Mar 2024): ¶ 4 split into ¶ 3, ¶ 4",
    "v4: ¶ 3 taken out",
    "v5: ¶ 3 put back as ¶ 9 · worked out from the wording",
  ]);
});

test("counts leave out what did not happen", () => {
  assert.equal(countLine({ unchanged: 2, removed: 1, added: 0 }), "2 unchanged · 1 taken out");
});
