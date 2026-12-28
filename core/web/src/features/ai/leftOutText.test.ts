import assert from "node:assert/strict";
import { test } from "node:test";
import { leftOutRecords, markedParts, recordsWords, UNTRANSLATED } from "./leftOutText.ts";

test("a translation is cut where a part was not translated", () => {
  assert.deepEqual(markedParts("Plain text."), ["Plain text."]);
  assert.deepEqual(markedParts(`Before.\n${UNTRANSLATED}\nAfter.`), ["Before.\n", null, "\nAfter."]);
  assert.deepEqual(markedParts(UNTRANSLATED), [null]);
});

test("records are named, and anything else is ignored", () => {
  assert.deepEqual(leftOutRecords(["Proposition P1", 3, "", null]), ["Proposition P1"]);
  assert.deepEqual(leftOutRecords(undefined), []);
  assert.match(recordsWords(["a"]), /this record/);
  assert.match(recordsWords(["a", "b"]), /these records/);
});
