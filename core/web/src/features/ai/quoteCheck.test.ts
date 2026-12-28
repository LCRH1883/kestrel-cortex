import assert from "node:assert/strict";
import { test } from "node:test";
import { aiWording, quoteCheckChip, worstQuoteCheck } from "./quoteCheck.ts";

test("each state has a mark and a word", () => {
  assert.deepEqual([quoteCheckChip("matches")?.tone, quoteCheckChip("matches")?.words], ["ok", "Matches the source"]);
  assert.deepEqual([quoteCheckChip("corrected")?.tone, quoteCheckChip("corrected")?.words], ["warn", "Corrected"]);
  assert.deepEqual([quoteCheckChip("not_found")?.tone, quoteCheckChip("not_found")?.words], ["bad", "Quote not found"]);
});

test("a match with text read from a scan is not a tick", () => {
  assert.deepEqual([quoteCheckChip("matches", true)?.tone, quoteCheckChip("matches", true)?.words], ["neutral", "Matches the scan's text"]);
  assert.match(quoteCheckChip("corrected", true)?.hint ?? "", /Compare the words with the page/);
  assert.deepEqual(quoteCheckChip("not_found", true), quoteCheckChip("not_found"));
});

test("unchecked quotes show no chip", () => {
  assert.equal(quoteCheckChip(undefined), null);
  assert.equal(quoteCheckChip("other"), null);
});

test("a row shows its worst quote", () => {
  assert.equal(worstQuoteCheck(["matches", "corrected"]), "corrected");
  assert.equal(worstQuoteCheck(["corrected", "not_found", "matches"]), "not_found");
  assert.equal(worstQuoteCheck(["matches", undefined]), "matches");
  assert.equal(worstQuoteCheck([undefined]), null);
});

test("the AI's wording is shown only when it differed", () => {
  assert.equal(aiWording("corrected", "paid the rent", "paid the deposit"), "paid the deposit");
  assert.equal(aiWording("matches", "paid the rent", "paid the rent"), "");
  assert.equal(aiWording("not_found", "", "made up words"), "made up words");
  assert.equal(aiWording("corrected", "same", "same"), "");
});
