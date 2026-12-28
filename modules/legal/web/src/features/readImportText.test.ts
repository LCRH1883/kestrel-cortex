import assert from "node:assert/strict";
import { test } from "node:test";
import { readImportText } from "./readImportText.ts";

test("a reviewer sees the actual text and line breaks in UTF-8 or marked UTF-16", async () => {
  const text = "name,roles\r\n솔빛,Defendant\r";
  assert.equal(await readImportText(new Blob(["\ufeff" + text])), text);
  const little = Buffer.from("\ufeff" + text, "utf16le");
  assert.equal(await readImportText(new Blob([little])), text);
  assert.equal(await readImportText(new Blob([little.swap16()])), text);
});

test("do not turn unreadable names into new records", async () => {
  await assert.rejects(readImportText(new Blob([new Uint8Array([0xe1, 0x01])])), /UTF-8/);
  await assert.rejects(readImportText(new Blob(["abc\0def"])), /null character/);
});
