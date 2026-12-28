import assert from "node:assert/strict";
import { test } from "node:test";
import { besides, byWarning, checksChip, nothingWords, numbersWords, quietWhenEmpty, shownChecks, type RowChecks, type SuggestionCheck } from "./checkWords.ts";
import type { SuggestionRow } from "./suggestionWords.ts";

const check = (code: string): SuggestionCheck => ({ code, level: "warning", short: "Short.", text: "Text." });
const checks = (warnings: number, notes: number, ran = true): RowChecks => ({ warnings, notes, codes: [], ran });

test("what might be wrong: the first three show, and the rest are counted", () => {
  const five = ["a", "b", "c", "d", "e"].map(check);
  assert.deepEqual(shownChecks(five, false).shown.map((c) => c.code), ["a", "b", "c"]);
  assert.equal(shownChecks(five, false).more, 2);
  assert.deepEqual(shownChecks(five, true), { shown: five, more: 0 });
  assert.equal(shownChecks(five.slice(0, 3), false).more, 0);
});

test("what might be wrong: nothing found names only what was compared and never says it is right", () => {
  assert.deepEqual(nothingWords(["dates", "names", "scan", "version"], true), [
    "The app has nothing to point out. It compared the dates, the names, how the page was read and the file version.",
    "It cannot tell if the words mean what AI says. Read them before you accept.",
  ]);
  assert.deepEqual(nothingWords(["version", "names"], false), [
    "The app has nothing to point out. It compared the names and the file version.",
    "It cannot tell if the words mean what the suggestion says. Read them before you accept.",
  ]);
  assert.equal(nothingWords(["amounts", "places", "references", "version"], false)[0],
    "The app has nothing to point out. It compared the reference numbers, the amounts, the addresses and the file version.");
  assert.equal(nothingWords(["scan"], true)[0], "The app has nothing to point out. It compared how the page was read.");
  assert.deepEqual(nothingWords(["scan"], true, ["dates", "names"]), [
    "The app has nothing to point out. It compared how the page was read.",
    "It did not check the date. Compare it with the words.",
    "It cannot tell if the words mean what AI says. Read them before you accept.",
  ]);
  // A translation whose numbers were compared, and one whose numbers were not.
  assert.equal(nothingWords(["numbers", "version"], true)[0], "The app has nothing to point out. It compared the numbers and the file version.");
  assert.ok(!nothingWords(["numbers", "version"], true).join(" ").includes("did not check"));
  assert.deepEqual(nothingWords(["version"], true, ["numbers"]), [
    "The app has nothing to point out. It compared the file version.",
    "It did not check the numbers. Compare them with the original.",
    "It cannot tell if the words mean what AI says. Read them before you accept.",
  ]);
  assert.equal(nothingWords([], true, ["numbers"])[1], "It did not check the numbers. Compare them with the original.");
  assert.equal(numbersWords(["numbers"]), "It did not check the numbers. Compare them with the original.");
  assert.equal(numbersWords(["dates"]), "");
  // A suggestion without a date: the date is neither compared nor missed.
  assert.ok(!nothingWords(["quote", "names"], true).join(" ").includes("date"));
  // The date was all there was to compare, and it could not be worked out.
  assert.deepEqual(nothingWords([], true, ["dates"]), ["The app could not check this one. Read the source before you accept."]);
  assert.deepEqual(nothingWords([], true), ["The app could not check this one. Read the source before you accept."]);
});

test("what might be wrong: the list's chip counts warnings and notes, and is amber only with a warning", () => {
  assert.deepEqual(checksChip(checks(1, 1)), { words: "2 things to check", tone: "warn", found: true });
  assert.deepEqual(checksChip(checks(0, 1)), { words: "1 thing to check", tone: "neutral", found: true });
  assert.deepEqual(checksChip(checks(0, 0)), { words: "Nothing to point out", tone: "neutral", found: false });
  assert.equal(checksChip(checks(0, 0, false)), null);
  assert.equal(checksChip(undefined), null);
});

test("what might be wrong: orders, tags and edits show the part only when there is something to say", () => {
  assert.deepEqual(["tag", "list_order", "binder_order", "draft_edits", "event"].map(quietWhenEmpty), [true, true, true, true, false]);
});

test("what might be wrong: rows with a warning come first, and notes alone do not put a row there", () => {
  const row = (key: string, c?: RowChecks) => ({ key, checks: c }) as SuggestionRow;
  const { look, clear } = byWarning([row("a", checks(0, 2)), row("b", checks(1, 0)), row("c")]);
  assert.deepEqual([look.map((r) => r.key), clear.map((r) => r.key)], [["b"], ["a", "c"]]);
  assert.equal(besides(checks(1, 0)), "");
  assert.equal(besides(checks(1, 1)), "1 more thing to check. Open it to read it.");
  assert.equal(besides(checks(2, 1)), "2 more things to check. Open it to read them.");
});
