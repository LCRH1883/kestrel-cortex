import assert from "node:assert/strict";
import test from "node:test";
import { answerOptions, answerValues } from "./answerWords.ts";

const m = (label: string, address: string, sent_at: string | null) => ({ label, from: [{ name: "", address }], sent_at });

test("only later messages from someone else can answer", () => {
  const thread = [m("A", "Dana@x.invalid", "2026-01-01T10:00:00Z"), m("Q", "dana@x.invalid", "2026-01-02T10:00:00Z"),
    m("B", "me@x.invalid", "2026-01-01T12:00:00Z"), m("C", "dana@X.invalid", "2026-01-03T10:00:00Z"),
    m("D", "me@x.invalid", "2026-01-04T10:00:00Z"), m("E", "me@x.invalid", null)];
  assert.deepEqual(answerOptions(thread, "Q").map((x) => x.label), ["D", "E"]);
  assert.deepEqual(answerOptions(thread, "gone"), []);
});

test("what is saved: a reply closes the request, another way only closes it, and nothing is picked for you", () => {
  const letters = [{ id: 5, versions: [{ id: 50, is_current: false }, { id: 51, is_current: true }] }];
  assert.equal(answerValues(undefined, undefined, letters), undefined);
  assert.equal(answerValues("other", undefined, letters), undefined);
  assert.deepEqual(answerValues("none", undefined, letters), { kind: "close" });
  assert.deepEqual(answerValues("email:COR-0007", undefined, letters), { kind: "response", closes: true, email_label: "COR-0007" });
  assert.deepEqual(answerValues("other", "letter:5", letters), { kind: "response", closes: true, entry_id: 5, version_id: 51 });
});
