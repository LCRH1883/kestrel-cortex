import assert from "node:assert/strict";
import test from "node:test";
import { readerOffset, sourceSelection } from "./textSelection.ts";

test("a reader selection reopens the same UTF-8 passage across emoji and Windows newlines", () => {
  const source = "🚲 update\r\nA📌 changed date.\r\n";
  const displayed = source.replace(/\r\n/g, "\n");
  const from = displayed.indexOf("📌");
  const to = displayed.indexOf(".");
  const range = sourceSelection(source, from, to);
  assert.equal([...source].slice(range.start, range.end).join(""), "📌 changed date");
  assert.equal(readerOffset(source, range.start), from);
  assert.equal(readerOffset(source, range.end), to);
  assert.deepEqual(sourceSelection(source, to, to), { start: range.end, end: range.end });
});
