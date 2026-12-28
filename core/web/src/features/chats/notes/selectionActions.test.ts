import assert from "node:assert/strict";
import { test } from "node:test";
import { canAnnotateChat, eventStart } from "./selectionActions.ts";

const filed = { code: "SYNTH", label: "E12", version: 2, generation: 3 };

test("only a writable, filed chat with a parse can expose annotation actions", () => {
  assert.equal(canAnnotateChat(filed, false, false), true);
  assert.equal(canAnnotateChat(filed, true, false), false);
  assert.equal(canAnnotateChat(filed, false, true), false);
  assert.equal(canAnnotateChat({ ...filed, generation: null }, false, false), false);
  assert.equal(canAnnotateChat(null, false, false), false);
});

test("chat events keep the first message's local clock, precision, zone and source wording", () => {
  const first = { sent_local: "2026-03-05T23:58:47", sent_raw: "5 March 2026, 11:58:47 p.m." };
  assert.deepEqual(eventStart({ ...first, precision: "second" }, "America/Vancouver"), {
    date: "2026-03-05",
    time: "23:58:47",
    timezone: "America/Vancouver",
    date_text: first.sent_raw,
  });
  assert.equal(eventStart({ ...first, precision: "minute" }).time, "23:58");
});

test("an undated first message keeps its wording without inventing a date", () => {
  assert.deepEqual(eventStart({ sent_local: null, sent_raw: "Yesterday", precision: "minute" }), {
    date_text: "Yesterday",
  });
  assert.deepEqual(eventStart(undefined), { date_text: "" });
});
