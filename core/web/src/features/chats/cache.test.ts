import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { evidenceAccessKey, refreshChatEvidence, refreshChatText, resetChatAccess } from "./cache.ts";

describe("chat data after evidence changes", () => {
  it("clears results immediately without requesting the revoked item again before the panel closes", async () => {
    const client = new QueryClient();
    const linked = [
      ["chats", "C1", "EV-1", "translations", 1, "page", 2, 3],
      ["chats", "C1", "timeline", "window"],
      ["chats", "C1", "compare"],
      ["search", "C1", "heron"],
      ["evidence", "C1", "chat-exhibit-copies", 1],
    ];
    const other = ["chats", "C2", "EV-1", "transcripts"];
    const panel = ["evidence", "C1", "EV-2", "chat-exhibits"];
    for (const key of [...linked, other, panel]) client.setQueryData(key, "previous");
    let reads = 0;
    const observer = new QueryObserver(client, { queryKey: panel, staleTime: Infinity, queryFn: () => ++reads });
    const stop = observer.subscribe(() => {});
    try {
      await resetChatAccess(client, "C1");
      for (const key of linked) assert.equal(client.getQueryData(key), undefined);
      assert.equal(client.getQueryData(other), "previous");
      assert.equal(reads, 0);
      stop();
      await resetChatAccess(client);
      assert.equal(client.getQueryData(other), undefined);
      assert.equal(client.getQueryData(panel), undefined);
    } finally {
      stop();
      client.clear();
    }
  });

  it("clears tagged reviews and advances affected evidence search revisions", async () => {
    const client = new QueryClient();
    const keys = [["review", "C1"], ["review", "C2"]];
    const observers = keys.map((queryKey) => new QueryObserver(client, {
      queryKey, queryFn: () => "fresh", meta: { dependsOnEvidenceAccess: true },
      staleTime: Infinity,
    }));
    const revisions = [evidenceAccessKey("C1"), evidenceAccessKey("C2")];
    for (const key of keys) client.setQueryData(key, "previous");
    for (const key of revisions) client.setQueryData(key, 0);
    const stop = observers[0].subscribe(() => {});
    try {
      const pending = resetChatAccess(client, "C1");
      assert.equal(client.getQueryData(keys[0]), undefined);
      assert.equal(client.getQueryData(keys[1]), "previous");
      assert.deepEqual(revisions.map((key) => client.getQueryData(key)), [1, 0]);
      await pending;
      assert.equal(client.getQueryData(keys[0]), "fresh");
      await resetChatAccess(client);
      assert.equal(client.getQueryData(keys[1]), undefined);
      assert.deepEqual(revisions.map((key) => client.getQueryData(key)), [2, 1]);
    } finally {
      stop();
      client.clear();
    }
  });

  it("supersedes an in-flight review that began before access changed", async () => {
    const client = new QueryClient();
    const queryKey = ["review", "C1"];
    let finishOldRead!: (result: string[]) => void;
    const oldRead = new Promise<string[]>((resolve) => { finishOldRead = resolve; });
    const signals: AbortSignal[] = [];
    const observer = new QueryObserver(client, {
      queryKey,
      meta: { dependsOnEvidenceAccess: true },
      queryFn: ({ signal }) => {
        signals.push(signal);
        return signals.length === 1 ? oldRead : [];
      },
    });
    const stop = observer.subscribe(() => {});
    try {
      await resetChatAccess(client, "C1");
      assert.equal(signals[0].aborted, true);
      finishOldRead(["revoked"]);
      await oldRead;
      assert.deepEqual(client.getQueryData(queryKey), []);
    } finally {
      finishOldRead([]);
      stop();
      client.clear();
    }
  });

  it("refreshes shared matches and exhibit warnings in every linked case", async () => {
    const client = new QueryClient();
    const keys = [
      ["chats", "C1", "EV-1", "media"],
      ["chats", "C2", "EV-1", "marks"],
      ["chats", "C1", "compare", { a: "EV-1", b: "EV-2" }],
      ["chats", "C2", "comparisons", 7],
      ["chats", "C1", "timeline", "search"],
      ["search", "C1", "heron"],
      ["evidence", "C2", "EV-3", "chat-exhibits"],
      ["evidence", "C1", "chat-exhibit-copies", 1],
    ];
    const unrelated = ["chats", "C1", "EV-2", "media"];
    for (const key of [...keys, unrelated]) client.setQueryData(key, "old");
    await refreshChatEvidence(client, "EV-1");
    for (const key of keys) assert.equal(client.getQueryState(key)?.isInvalidated, true);
    assert.equal(client.getQueryState(unrelated)?.isInvalidated, false);
    client.clear();
  });

  it("refreshes searches and translation eligibility after a transcript correction", async () => {
    const client = new QueryClient();
    const keys = [
      ["chats", "C1", "EV-1", "transcripts", 1],
      ["chats", "C1", "EV-1", "translations", 1, "layers", 1],
      ["chats", "C1", "EV-1", "transcript-search", 1, 2, "heron"],
      ["chats", "C1", "timeline", "search"],
      ["search", "C1", "heron"],
    ];
    const other = ["chats", "C1", "EV-2", "transcripts", 1];
    for (const key of [...keys, other]) client.setQueryData(key, "old");
    await refreshChatText(client, "C1", "EV-1");
    for (const key of keys) assert.equal(client.getQueryState(key)?.isInvalidated, true);
    assert.equal(client.getQueryState(other)?.isInvalidated, false);
    client.clear();
  });
});
