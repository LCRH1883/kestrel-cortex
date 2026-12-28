import assert from "node:assert/strict";
import test from "node:test";
import { attachedCorrRows, byDate, filteredMailRows, messageCorrRow, stepRow, writtenCorrRow } from "./corrRows.ts";
import type { MessageRow } from "./types.ts";

const mail = (over: Partial<MessageRow>): MessageRow => ({
  label: "COR-1", type: "email", subject: "Site visit", from: [{ name: "Approvals", address: "a@example.invalid" }],
  to: [{ name: "", address: "j@example.invalid" }], sent_at: "2024-05-10T22:30:00Z", sent_at_reported: "2024-05-10T15:30:00-07:00",
  sent_at_raw: "", attachment_count: 1, thread_count: 2, parse_status: "parsed", derived: false, ...over,
});
const draft = writtenCorrRow({ key: "letter-1", title: "Reminder", way: "draft", stage: "Ready for signature", who: "To X", secondary: "", date: null });

test("a message says which way it went, and to whom", () => {
  const got = messageCorrRow(mail({ direction: "incoming" }));
  assert.deepEqual([got.section, got.wayText, got.who, got.day], ["Email", "Received", "Approvals", "2024-05-10"]);
  const sent = messageCorrRow(mail({ direction: "outgoing", type: "fax", subject: "" }));
  assert.deepEqual([sent.section, sent.wayText, sent.who, sent.subject, sent.second],
    ["Other correspondence", "Sent", "To j@example.invalid", "(no subject)", "Fax"]);
  assert.equal(messageCorrRow(mail({})).wayText, "Not known");
  assert.equal(draft.wayText, "Ready for signature");
});

test("newest first keeps undated drafts on top and undated mail last", () => {
  const rows = [
    messageCorrRow(mail({ label: "old", sent_at: "2024-01-01T00:00:00Z" })), messageCorrRow(mail({ label: "none", sent_at: null, sent_at_reported: "" })),
    draft, messageCorrRow(mail({ label: "new" })),
  ];
  assert.deepEqual(byDate(rows, true).map((r) => r.key), ["letter-1", "new", "old", "none"]);
  assert.deepEqual(byDate(rows, false).map((r) => r.key), ["letter-1", "old", "new", "none"]);
});

test("the arrow keys pass over letters attached to email", () => {
  const email = mail({ attached_letters: [{ label: "EV-2", filename: "letter.pdf", path: "1.2", version: 1, kind: "pdf" }] });
  const attached = attachedCorrRows(email);
  assert.deepEqual([attached[0].key, attached[0].section, attached[0].subject], ["COR-1:1.2", "Letters", "letter.pdf"]);
  const rows = [messageCorrRow(email), ...attached, draft];
  assert.equal(stepRow(rows, 0, 1), 2);
  assert.equal(stepRow(rows, 2, -1), 0);
  assert.equal(stepRow(rows, 2, 1), 2);
});

test("the line under the subject is the first sentence, after the kind of a fax or chat", () => {
  assert.equal(messageCorrRow(mail({ first_line: "Thank you, noted." })).second, "Thank you, noted.");
  assert.equal(messageCorrRow(mail({ type: "fax", first_line: "" })).second, "Fax");
  assert.equal(messageCorrRow(mail({})).second, "");
  assert.equal(attachedCorrRows(mail({ first_line: "Hello there.", attached_letters: [{ label: "EV-2", filename: "a.pdf", path: "1.2", version: 1, kind: "pdf" }] }))[0].second, "");
});

test("type filters separate an attachment from its parent and respect the written channel", () => {
  const email = mail({ attached_letters: [{ label: "COR-22", filename: "Letter.pdf", path: "1.2", version: 1, kind: "pdf" }] });
  const kinds = (type: string, attachments = true) => filteredMailRows([email], type, attachments).map((r) => r.kind);
  assert.deepEqual(kinds("letter"), ["attached"]);
  assert.deepEqual(kinds("letter", false), []);
  assert.deepEqual(kinds("email"), ["message"]);
  assert.deepEqual(kinds(""), ["message", "attached"]);
  const section = (channel: string) => writtenCorrRow({
    key: "letter-1", title: "Update", channel, way: "draft", who: "To X", secondary: "", date: null,
  }).section;
  assert.equal(section("email"), "Email");
  assert.equal(section("letter"), "Letters");
  assert.equal(section("fax"), "Other correspondence");
  assert.equal(section("memo"), "Other correspondence");
});
