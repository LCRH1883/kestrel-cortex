import assert from "node:assert/strict";
import test from "node:test";
import { hiddenWords, problemWords, totalWords } from "./fileProblemWords.ts";

test("a problem says what happened when that is known", () => {
  assert.equal(problemWords({ status_label: "Failed", error: "The PDF is locked." }), "Failed: The PDF is locked.");
  assert.equal(problemWords({ status_label: "Needs review", error: "" }), "Needs review");
});

test("files that cannot be named are counted, and only when there are some", () => {
  assert.equal(hiddenWords(0), "");
  assert.match(hiddenWords(1), /^1 file is not named/);
  assert.match(hiddenWords(3), /^3 files are not named/);
});

test("a cut-off list says so", () => {
  assert.equal(totalWords(12, 12), "");
  assert.equal(totalWords(200, 340), "This list covers the newest 200 of 340.");
});
