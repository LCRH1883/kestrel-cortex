import assert from "node:assert/strict";
import { test } from "node:test";
import { COPIES_PAGE_SIZE, changedWords, copiesPath, printedWords, warningWords } from "./copies.ts";

test("a page of copies is asked for by number and size", () => {
  assert.equal(copiesPath("C1"), `proceedings/C1/chat-exhibits?page=1&page_size=${COPIES_PAGE_SIZE}`);
  assert.equal(copiesPath("C1", 3, 20), "proceedings/C1/chat-exhibits?page=3&page_size=20");
  assert.equal(copiesPath("C1", 0), `proceedings/C1/chat-exhibits?page=1&page_size=${COPIES_PAGE_SIZE}`);
});

test("what a copy printed is said in words", () => {
  assert.equal(printedWords({ pages: 2, translations: false, transcripts: 0, files: 0 }), "Messages only");
  assert.equal(printedWords({ pages: 2, translations: true, transcripts: 0, files: 0 }), "Translations");
  assert.equal(
    printedWords({ pages: 2, translations: true, transcripts: 1, files: 3 }),
    "Translations · 1 transcript · 3 files",
  );
  assert.equal(printedWords({ pages: 2, translations: false, transcripts: 2, files: 1 }), "2 transcripts · 1 file");
  assert.equal(
    printedWords({ pages: 2, translations: true, transcripts: 2, transcript_translations: 1, files: 2 }),
    "Translations · 2 transcripts · 1 transcript translation · 2 files",
  );
  assert.equal(
    printedWords({ pages: 2, translations: true, transcripts: 3, transcript_translations: 3, files: 3 }),
    "Translations · 3 transcripts · 3 transcript translations · 3 files",
  );
});

test("a changed source is counted in words, and nothing is said when none changed", () => {
  assert.equal(warningWords(0), "");
  assert.equal(warningWords(2), "Source changed (2)");
  assert.equal(changedWords(0, 12), "");
  assert.equal(changedWords(1, 12), "1 of 12 on this page has a changed source");
  assert.equal(changedWords(3, 12), "3 of 12 on this page have a changed source");
});
