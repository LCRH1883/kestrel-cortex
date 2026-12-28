import assert from "node:assert/strict";
import { test } from "node:test";
import { QueryClient } from "@tanstack/react-query";
import { includeArchiveChanges, MAX_REPORT_FINDINGS, reportDraftKey } from "./reportDraft.ts";

test("adding archive changes keeps the title and selections within the current investigation and account", () => {
  const client = new QueryClient();
  client.setQueryData(["session"], { authenticated: true, username: "reviewer" });
  const key = reportDraftKey(client, 5);
  client.setQueryData(key, { title: "Catalog comparison", findings: [18] });
  includeArchiveChanges(client, 5, [42, 18, 43], "/comparison-a");
  includeArchiveChanges(client, 5, [43, 42], "/comparison-b");
  assert.deepEqual(client.getQueryData(key), {
    title: "Catalog comparison", findings: [18, 42, 43], comparison: "/comparison-b", dirty: true,
  });
  assert.equal(client.getQueryData(reportDraftKey(client, 6)), undefined);
  client.setQueryData(["session"], { authenticated: true, username: "another-reviewer" });
  assert.equal(client.getQueryData(reportDraftKey(client, 5)), undefined);
  client.clear();
});

test("a batch uses only free places in the draft and can be retried at the limit", () => {
  const client = new QueryClient();
  const key = reportDraftKey(client, 5);
  const findings = Array.from({ length: MAX_REPORT_FINDINGS - 1 }, (_, i) => i + 1);
  const original = { title: "Capture review", findings, comparison: "/first" };
  client.setQueryData(key, original);
  assert.equal(includeArchiveChanges(client, 5, [1, 100, 101], "/second"), false);
  assert.deepEqual(client.getQueryData(key), original);
  assert.equal(includeArchiveChanges(client, 5, [1, 100], "/second"), true);
  assert.equal(includeArchiveChanges(client, 5, [1, 100], "/second"), true);
  assert.deepEqual(client.getQueryData(key), { ...original, findings: [...findings, 100], comparison: "/second", dirty: true });
  client.clear();
});
