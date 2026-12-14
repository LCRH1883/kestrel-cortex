import assert from "node:assert/strict";
import test from "node:test";
import type { ImportResponse } from "@caseorg/api-client/api";
import { importQueue, importResult, type FileState } from "./importQueue.ts";

test("only a checked duplicate opens the choice to record a separate item", () => {
  const existing = { code: "duplicate_evidence", duplicate_of: ["EV-0001"] };
  assert.deepEqual(importResult(409, existing), { status: "duplicate", labels: existing.duplicate_of });
  assert.throws(() => importResult(409, { detail: "Numbering unavailable" }), /Numbering unavailable/);
  assert.throws(() => importResult(200, null), /Upload failed/);
  assert.equal(importResult(201, { label: "EV-0002", duplicate_of: existing.duplicate_of }).status, "done");
});

const states: Record<string, FileState> = {
  mail: { requestId: "a", status: "done", result: { area: "correspondence" } as ImportResponse },
  item: { requestId: "b", status: "done", result: { area: "" } as ImportResponse },
  match: { requestId: "c", status: "duplicate", labels: ["EV-0001"] },
  failed: { requestId: "d", status: "error", error: "Interrupted" },
};
const queue = (...ids: string[]) => importQueue(ids.map((uid) => ({ uid })), states, "evidence");

test("retry includes only failed and unsubmitted files, never existing matches or successes", () => {
  const batch = queue("mail", "item", "match", "failed", "new");
  assert.equal(batch.hasErrors, true);
  assert.deepEqual([...batch.pending], ["failed", "new"]);
  assert.equal(queue("match").lockDestination, true);
  assert.equal(queue("match").pending.size, 0);
  assert.equal(queue("failed").lockDestination, true);
  assert.equal(queue("item", "failed").destination, undefined);
});

test("removed rows do not leave stale errors, lock the destination or affect navigation", () => {
  assert.equal(queue("new").hasErrors, false);
  assert.equal(queue("new").lockDestination, false);
  assert.equal(queue("item", "match").destination, undefined);
  assert.equal(queue("item").destination, "evidence");
});

test("view follows actual filing area, without promising one destination for mixed batches", () => {
  assert.equal(queue("mail").destination, "correspondence");
  assert.equal(queue("item", "mail").destination, undefined);
});
