// Run: node --test modules/legal/web/src/features/people/summaryWords.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { knownDate, messagesSent, messageWords, reasonWords, statementWords, tiedWords } from "./summaryWords.ts";

const day = (iso: string) => `day ${iso}`;

test("messages are spelled out, and only what was sent", () => {
  const m = { emails: 2, letters: 1, chat_messages: 1300 };
  assert.equal(messagesSent(m), 1303);
  assert.equal(messageWords(m), "2 emails, 1 letter, 1,300 chat messages");
  assert.equal(messageWords({ emails: 0, letters: 0, chat_messages: 0 }), "No messages sent");
});

test("a month or a year is never given a day", () => {
  assert.equal(knownDate("2024-04", day), "Apr 2024");
  assert.equal(knownDate("2024", day), "2024");
  assert.equal(knownDate("2024-04-03", day), "day 2024-04-03");
});

test("what ties someone to the case, in one line", () => {
  assert.equal(tiedWords({ took_part: 3, account: 1 }), "Took part in 3 events · gave 1 account");
  assert.equal(tiedWords({ received: 1, witness: 1 }), "Received in 1 event · witness to 1 event");
  assert.equal(tiedWords({ testimony: 1, testimony_theirs: 2 }), "1 testimony excerpt · 2 excerpts the other side marked");
  assert.equal(tiedWords({ linked: 1 }), "You linked 1 claim");
  assert.equal(tiedWords({}), "");
  assert.equal(reasonWords(["Took part in this event", "Gave an account of this event"]),
    "Took part in this event, gave an account of this event");
});

test("a statement says what it is and when it was given", () => {
  assert.equal(statementWords({ kind: "transcript", date: "2025-09-18" }, day), "Testified day 2025-09-18");
  assert.equal(statementWords({ kind: "account", date: null }, day), "Account, no date");
});
