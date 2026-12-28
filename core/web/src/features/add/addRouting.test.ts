import assert from "node:assert/strict";
import test from "node:test";
import { addLabel, destOptions, guessDest, isMailFile, planProblem, screenDest } from "./addRouting.ts";

test("saved email goes to Correspondence, chat exports to Chats, everything else to Evidence", () => {
  assert.equal(guessDest("RE: delivery schedule.msg"), "correspondence");
  assert.equal(guessDest("archive.MBOX"), "correspondence");
  assert.equal(guessDest("WhatsApp Chat - R Okafor.zip"), "chats");
  assert.equal(guessDest("KakaoTalk_Chats_2025-03-12.txt"), "chats");
  assert.equal(guessDest("sms_backup.txt"), "chats");
  assert.equal(guessDest("Invoice-2291.pdf"), "evidence");
  assert.equal(guessDest("site notes.txt"), "evidence");
  assert.equal(guessDest("chatham-lease.pdf"), "evidence");
  assert.equal(guessDest("WhatsApp Image 2025-03-12.jpeg"), "evidence");
});

test("opened on a correspondence screen, plain documents default to Correspondence", () => {
  assert.equal(screenDest("/c/C1/correspondence"), "correspondence");
  assert.equal(screenDest("/correspondence/inbox"), "correspondence");
  assert.equal(screenDest("/c/C1/letters/L-1"), "correspondence");
  assert.equal(screenDest("/c/C1/evidence"), undefined);
  assert.equal(guessDest("letter.pdf", "correspondence"), "correspondence");
  assert.equal(guessDest("WhatsApp Chat.zip", "correspondence"), "chats");
});

test("mail files can only be correspondence; court documents need a case", () => {
  const mail = destOptions("a.eml", true).filter((o) => !o.disabled).map((o) => o.value);
  assert.deepEqual(mail, ["correspondence"]);
  const noCase = destOptions("a.pdf", false).filter((o) => !o.disabled).map((o) => o.value);
  assert.deepEqual(noCase, ["evidence", "correspondence", "chats"]);
  assert.equal(destOptions("a.pdf", true).every((o) => !o.disabled), true);
});

test("hand-offs that open another screen cannot be combined", () => {
  assert.equal(planProblem(["evidence", "correspondence", "chats", "chats"], true), null);
  assert.equal(planProblem(["evidence", "court"], true), null);
  assert.match(planProblem(["court", "court"], true) ?? "", /one at a time/);
  assert.match(planProblem(["court", "chats"], true) ?? "", /separately/);
  assert.match(planProblem(["court"], false) ?? "", /belong to a case/);
});

test("the button counts the files", () => {
  assert.equal(addLabel(0), "Add");
  assert.equal(addLabel(1), "Add 1 file");
  assert.equal(addLabel(4), "Add 4 files");
});

test("saved email is recognised whatever the case of its extension", () => {
  assert.equal(isMailFile("Letter from landlord.EML"), true);
  assert.equal(isMailFile("inbox.mbox"), true);
  assert.equal(guessDest("Chat archive.MAILDIR.ZIP"), "correspondence");
  assert.equal(isMailFile("Mailbox.maildir.zip"), true);
  assert.equal(isMailFile("note.msg"), true);
  assert.equal(isMailFile("scan.pdf"), false);
  assert.equal(isMailFile("eml.txt"), false);
});

test("case documents stay out of the evidence upload queue unless explicitly selected", () => {
  assert.equal(screenDest("/c/C1/documents/27"), "court");
  assert.equal(guessDest("filed.pdf", screenDest("/c/C1/documents")), "court");
  const productGuess = (name: string) => name.endsWith(".pdf") ? "court" as const : undefined;
  assert.equal(guessDest("document.pdf"), "evidence");
  assert.equal(guessDest("document.pdf", undefined, productGuess), "court");
  assert.equal(guessDest("Re: Response to Civil Claim.eml", "court"), "correspondence");
  assert.equal(guessDest("document.pdf", "correspondence", productGuess), "correspondence");
  assert.equal(guessDest("document.pdf", "evidence", productGuess), "evidence");
  assert.equal(guessDest("Claim expense invoice.pdf"), "evidence");
});
