// Run: node --test core/web/src/features/chats/media/words.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { canAdd, groupBySeq, linkWords, whereWords, type ChatMedia, type MediaFile, type MediaLink } from "./words.ts";

const link = (id: number, seq: number, over: Partial<MediaLink> = {}): MediaLink => ({
  id, seq, match: "exact_name", match_label: "The message names the file", status: "confirmed", status_label: "Confirmed", ...over,
});
const file = (id: number, name: string, links: MediaLink[], over: Partial<MediaFile> = {}): MediaFile => ({
  id, name, path: name, size: 10, kind: "photo", kind_label: "Photo", media_type: "image/jpeg", sha256: "0".repeat(64),
  added: null, flags: [], links, matched: links.some((l) => l.status !== "rejected"), ...over,
});
const media = (files: MediaFile[], missing: ChatMedia["missing"] = []): ChatMedia => ({
  index: { status: "done", status_label: "Listed", detail: "", entries: files.length, skipped: [], finished_at: null },
  part_of: { label: "EV-0123", title: "Chat" }, chat_flags: [], files, unmatched: [], missing, generation: 1,
});

describe("groupBySeq", () => {
  it("puts each file under the message that sent it, by name", () => {
    const m = media([file(1, "b.jpg", [link(1, 2)]), file(2, "a.jpg", [link(2, 2)]), file(3, "c.jpg", [])]);
    const by = groupBySeq(m);
    assert.deepEqual([...by.keys()], [2]);
    assert.deepEqual(by.get(2)?.files.map((f) => f.file.name), ["a.jpg", "b.jpg"]);
  });
  it("keeps a suggestion, drops a rejected one, and lists names without a file", () => {
    const m = media(
      [file(1, "a.jpg", [link(1, 6, { match: "numbering", status: "suggested" })]),
       file(2, "b.jpg", [link(2, 7, { match: "numbering", status: "rejected" })])],
      [{ seq: 4, name: "gone.jpg", code: "not_in_export", text: "Named but not in this export" }],
    );
    const by = groupBySeq(m);
    assert.equal(by.get(6)?.files.length, 1);
    assert.equal(by.has(7), false);
    assert.equal(by.get(4)?.missing[0].text, "Named but not in this export");
  });
  it("is empty before the list has loaded", () => assert.equal(groupBySeq(undefined).size, 0));
});

describe("wording", () => {
  const part = { label: "EV-0123" };
  it("says the file is part of the chat until it is added", () => {
    const f = file(1, "IMG-1.jpg", []);
    assert.equal(whereWords(f, part), "part of EV-0123 (chat), file IMG-1.jpg");
    assert.equal(canAdd(f), true);
  });
  it("shows the file's own label once added", () => {
    const f = file(1, "IMG-1.jpg", [], { added: { here: true, label: "EV-0200", title: "IMG-1.jpg" } });
    assert.equal(whereWords(f, part), "EV-0200 (its own evidence item), file IMG-1.jpg");
    assert.equal(canAdd(f), false);
  });
  it("does not name an item this case can't see", () => {
    const f = file(1, "IMG-1.jpg", [], { added: { here: false, label: null, title: null } });
    assert.match(whereWords(f, part), /^part of EV-0123 \(chat\).*added as evidence in another case$/);
    assert.equal(canAdd(f), false);
  });
  it("says a numbering match is a suggestion until confirmed", () => {
    assert.equal(linkWords(link(1, 2)), null);
    assert.match(linkWords(link(1, 2, { match: "numbering", status: "suggested" })) ?? "", /not confirmed$/);
    assert.match(linkWords(link(1, 2, { match: "numbering", status: "confirmed" })) ?? "", /confirmed by you$/);
  });
});
