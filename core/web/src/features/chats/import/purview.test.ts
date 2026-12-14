// Run: node --test core/web/src/features/chats/import/purview.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { groupByConversation, mergePurviewPages, plural, purviewDone } from "./purview.ts";
import type { PurviewFile, PurviewResponse } from "./types.ts";

function file(name: string, over: Partial<PurviewFile> = {}): PurviewFile {
  return {
    file: `Items.1.001.X_files/Exchange/sam.lee@example.test/TeamsMessagesData/${name}`, name, status: "imported",
    label: "EV-0001", title: name, custodian: "Sam Lee", conversation_name: "", thread_id: "", in_report: true,
    duplicate_of: [], duplicate_elsewhere: false, ...over,
  };
}

function page(over: Partial<PurviewResponse>): PurviewResponse {
  return {
    proceeding: "C1", export: { folder: "X", name: "X", date: "", reports: [], columns_missing: [] },
    total: 3, offset: 0, next_offset: null, chats: [], kept: [], failed: [], gaps: [], gap_count: 0, other_files: 0,
    ...over,
  };
}

describe("mergePurviewPages", () => {
  it("adds each page's files and keeps the newest page's position and gaps", () => {
    const first = page({ next_offset: 2, chats: [file("a.html")], kept: [file("m.html")] });
    const second = page({ offset: 2, chats: [file("b.html")], failed: [{ file: "c", name: "c", error: "x" }], gap_count: 4 });
    const all = mergePurviewPages(mergePurviewPages(null, first), second);
    assert.deepEqual(all.chats.map((c) => c.name), ["a.html", "b.html"]);
    assert.equal(all.kept.length, 1);
    assert.equal(all.offset, 0);
    assert.equal(all.next_offset, null);
    assert.equal(all.gap_count, 4);
    assert.equal(purviewDone(all), 4);
  });
});

describe("groupByConversation", () => {
  it("groups files by ThreadId, then by conversation name, and leaves unnamed files alone", () => {
    const groups = groupByConversation([
      file("a1.html", { thread_id: "19:aa", conversation_name: "Alex" }),
      file("b.html", { conversation_name: "Robin" }),
      file("a2.html", { thread_id: "19:aa", conversation_name: "Alex" }),
      file("x.html"),
      file("y.html"),
    ]);
    assert.deepEqual(groups.map((g) => [g.name, g.files.length]), [["Alex", 2], ["Robin", 1], ["x.html", 1], ["y.html", 1]]);
  });
});

describe("plural", () => {
  it("counts in words", () => {
    assert.equal(plural(1, "chat"), "1 chat");
    assert.equal(plural(2, "gap"), "2 gaps");
  });
});
