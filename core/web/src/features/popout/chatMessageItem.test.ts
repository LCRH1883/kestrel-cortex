import assert from "node:assert/strict";
import test from "node:test";
import { chatMessageId, readChatMessageId } from "./chatMessageItem.ts";

test("a chat message's id reads back as it was made", () => {
  for (const at of [
    { label: "EV-0007", seq: 12, v: undefined, gen: undefined },
    { label: "EV-0007", seq: 12, v: 1, gen: undefined },
    { label: "EV-0007", seq: 12, v: 2, gen: 3 },
  ]) assert.deepEqual(readChatMessageId(chatMessageId(at)), at);
});

test("a reading without its version is left out, so it is never read as a version", () => {
  assert.equal(chatMessageId({ label: "EV-0007", seq: 12, gen: 3 }), "EV-0007:12");
});

test("anything else is not a chat message", () => {
  for (const id of ["", "EV-0007", "EV-0007:", "EV-0007:x", "EV-0007:1:2:3:4", ":1"]) assert.equal(readChatMessageId(id), null);
});
