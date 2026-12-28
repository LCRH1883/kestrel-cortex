import assert from "node:assert/strict";
import { test } from "node:test";
import { eitherCase, filedWords, fitWords, suggestedCases, suggestedFirst, type MessageHint } from "./caseHintWords.ts";

test("suggested cases come first, in the order suggested, then the rest", () => {
  const cases = [{ code: "C1" }, { code: "C2" }, { code: "C3" }];
  const hint = { proceeding: "C3", matched: 1, reasons: ["Same thread"] };
  const gone = { proceeding: "C9", matched: 1, reasons: [] };
  assert.deepEqual(suggestedFirst(cases, [gone, hint]), [{ code: "C3", hint }, { code: "C1" }, { code: "C2" }]);
  assert.deepEqual(suggestedFirst(cases, []), cases);
});

test("fit words only show when some of several items fit", () => {
  assert.equal(fitWords(2, 3), "Fits 2 of 3 selected items");
  assert.equal(fitWords(3, 3), "");
  assert.equal(fitWords(1, 1), "");
});

const fits = (proceeding: string, kind: string, short: string, text: string) => ({ proceeding, reasons: [{ kind, short, text }] });
const thread = (code: string) => fits(code, "thread", "Same thread", `In ${code}'s thread.`);
const earlier = (code: string) => fits(code, "correspondent", "Earlier emails", `Emails in ${code}.`);
const answer = (clear: boolean, ...suggestions: MessageHint["suggestions"]): MessageHint => ({ clear, suggestions });

test("one clear case says why; a weaker second case is not named", () => {
  assert.deepEqual(suggestedCases(answer(true, thread("C1"), earlier("C3"))),
    { codes: ["C1"], short: "Same thread", why: "In C1's thread." });
  assert.equal(suggestedCases(answer(false)), undefined);
  assert.equal(suggestedCases(undefined), undefined);
});

test("equal cases are all named, never one of them, and a weaker third is left out", () => {
  const two = suggestedCases(answer(false, thread("C1"), thread("C3"), earlier("C2")));
  assert.deepEqual([two?.codes, two?.short, two?.why],
    [["C1", "C3"], "Fits both equally", "C1: In C1's thread.\nC3: In C3's thread."]);
  assert.equal(suggestedCases(answer(false, thread("C1"), thread("C2"), thread("C3")))?.short, "Fits all 3 equally");
  assert.equal(eitherCase(["C1", "C3"]), "C1 or C3");
  assert.equal(eitherCase(["C1", "C2", "C3"]), "C1, C2 or C3");
});

test("the note after filing gives the number in the case, and mentions attachments only when there are some", () => {
  assert.equal(filedWords("COR-0032", "C1", true), "COR-0032 filed in C1. Its attachments went with it.");
  assert.equal(filedWords("COR-0032", "C1", false), "COR-0032 filed in C1.");
});
