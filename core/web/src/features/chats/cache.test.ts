import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { refreshChatEvidence, refreshChatText, resetChatAccess } from "./cache.ts";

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
