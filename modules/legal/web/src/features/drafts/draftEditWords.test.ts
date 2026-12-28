import assert from "node:assert/strict";
import { test } from "node:test";
import { draftEditState } from "./draftEditWords.ts";

test("suggested edits need a Word draft that may be used here", () => {
  const row = { id: 3, title: "Reply", format: "docx", restricted: false };
  assert.deepEqual(draftEditState(row), { ok: true });
  assert.match((draftEditState({ ...row, format: "markdown" }) as { why: string }).why, /Word copy/);
  assert.match((draftEditState({ ...row, restricted: true }) as { why: string }).why, /read-only/);
  assert.equal(draftEditState(undefined).ok, false);
});
