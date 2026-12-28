import assert from "node:assert/strict";
import test from "node:test";
import {
  buttonName, citedWords, citeOf, countWords, fits, isParagraphNumber, joinWords, nextKey, notFoundWords, pageWords, quotation,
  flowLines, flowSection, placeOf, quoteText, reportPage, shownText, rangeOf, reasonWords, shorten,
} from "./decisionKeys.ts";
import type { DecisionPiece } from "./types.ts";

const part = (text: string, heading = false) => ({ block: "b", page: 1, start: 0, end: text.length, text, quoted: false, heading });
const piece = (key: string, number: string, state: DecisionPiece["state"] = "read", parts = [part(`Text of ${key}.`)]): DecisionPiece =>
  ({ key, number, state, reason: state === "check" ? "gap" : "", read_as: state === "check" ? "10" : "", page: 4, parts });
const all = [piece("t", "", "text"), piece("a", "8"), piece("b", "9"), piece("c", "", "check"), piece("d", "11")];

test("an unsure number is never named, only what a person typed", () => {
  assert.equal(buttonName(all[1], {}), "Paragraph 8");
  assert.equal(buttonName(all[3], {}), "Number not certain, page 4");
  assert.equal(buttonName(all[3], { c: "10" }), "Paragraph 10, number typed by you");
});

test("arrow keys go from number to number, over the text before the first, and stop at the ends", () => {
  assert.equal(nextKey(all, "a", "ArrowDown"), "b");
  assert.equal(nextKey(all, "a", "ArrowUp"), "a");
  assert.equal(nextKey(all, "d", "ArrowDown"), "d");
  assert.equal(nextKey(all, "b", "End"), "d");
  assert.equal(nextKey(all, "d", "Home"), "a");
  assert.equal(nextKey(all, "a", "x"), null);
});

test("a range reads the same from either end and has a longest length", () => {
  assert.deepEqual(rangeOf(all, "d", "a").map((p) => p.key), ["a", "b", "c", "d"]);
  assert.deepEqual(rangeOf(all, "a", "gone"), []);
  assert.equal(fits([piece("x", "1", "read", Array.from({ length: 51 }, () => part("x")))]), false);
});

test("a citation needs sure or typed numbers at both ends", () => {
  assert.deepEqual(citeOf([all[1]], {}), { start: "8", end: "", typed: false });
  assert.deepEqual(citeOf(all.slice(1), {}), { start: "8", end: "11", typed: false });
  assert.deepEqual(citeOf([all[3]], {}), { why: "Check the paragraph number first" });
  assert.deepEqual(citeOf([all[2], all[3]], { c: "10" }), { start: "9", end: "10", typed: true });
  assert.deepEqual(citeOf([all[2], all[3]], { c: "3" }), { why: "These numbers are not in order" });
  assert.equal(citedWords({ start: "8", end: "11", typed: false }), "Paragraphs 8–11");
});

test("copied words keep their paragraphs, and only the printed line ends go", () => {
  assert.equal(joinWords([{ key: "a", text: "neither letter\nwas " }, { key: "a", text: "answered." }, { key: "b", text: "Next." }]),
    "neither letter was answered.\nNext.");
  assert.equal(quotation(" Silence is not a refusal. ", "2021 BCSC 9901 at para 15"), "“Silence is not a refusal.” (2021 BCSC 9901 at para 15)");
});

test("the quotation box leaves a heading at the end out of what is highlighted", () => {
  const { text, to } = quoteText([piece("a", "8", "read", [part("The words."), part("Conclusion", true)])]);
  assert.equal(text, "The words. Conclusion");
  assert.equal(text.slice(0, to), "The words.");
});

test("a printed page reads as running text, and its short lines stay apart", () => {
  assert.equal(flowLines("Reasons\nThe defendant had the letter in its\noffice for six weeks. It was read\nand put away.\nThe damages are another matter, and"),
    "Reasons\nThe defendant had the letter in its office for six weeks. It was read and put away.\nThe damages are another matter, and");
});

test("wording", () => {
  assert.equal(countWords({ state: "numbered", counts: { read: 42, check: 0 } }), "42 numbered paragraphs");
  assert.equal(countWords({ state: "partly", counts: { read: 27, check: 1 } }), "28 paragraphs, 1 to check");
  assert.equal(countWords({ state: "none", counts: { read: 0, check: 0 } }), "No paragraph numbers");
  const pdf = { label: "EV-1", version: 1, latest_version: 1, kind: "pdf", ocr: false, unofficial: false };
  assert.equal(pageWords(3, pdf, false), "Page 3 of the PDF");
  assert.equal(pageWords(3, pdf, true), "Page 3");
  assert.equal(notFoundWords("50", { last_number: 28, counts: { read: 27, check: 1 } }), "There is no paragraph 50 in this copy.");
  assert.match(notFoundWords("10", { last_number: 28, counts: { read: 27, check: 1 } }), /not sure where paragraph 10 is/);
  for (const r of ["twice", "quoted", "gap", "after_gap", "restart", "scan", "run_in", "layout"]) {
    assert.notEqual(reasonWords(r), reasonWords("something else"));
  }
  assert.equal(shorten("Silence is not a refusal and nobody was told that it was", 30), "Silence is … that it was");
  assert.deepEqual(["15", "15.1", "15A", "iv", "", "15 and 16", "<b>"].map(isParagraphNumber), [true, true, true, true, false, false, false]);
});

test("a section reads as running text, its lists and blank lines stay, and every place keeps its offset", () => {
  const text = "Neither letter was answered\nbefore the work was stopped.\n\nThe owner asked for:\n- a roof\n  that holds\n(a) one\nmore";
  const shown = flowSection(text);
  assert.equal(shown, "Neither letter was answered before the work was stopped.\n\nThe owner asked for:\n- a roof   that holds\n(a) one more");
  assert.equal(shown.length, text.length);
  assert.equal(shown.indexOf("stopped"), text.indexOf("stopped"));
  const quoted = { ...part("one\ntwo"), page: null, quoted: true };
  assert.equal(shownText(quoted, false), "one\ntwo");
  assert.equal(shownText({ ...quoted, quoted: false }, false), "one two");
});

test("words copied from a section keep its lists, and lose only the file's own line ends", () => {
  const p = piece("a", "8", "read", [{ ...part("It said\nthis:\n- one\n- two"), page: null }, { ...part("And then."), page: null }]);
  assert.equal(quoteText([p]).text, "It said this:\n- one\n- two\nAnd then.");
});

test("a number typed in the form goes to the paragraph that carries it; an unsure one stays where it was pressed", () => {
  assert.deepEqual(placeOf("9", all[1], all, {}), { key: "b", typed: false });
  assert.deepEqual(placeOf("9", all[3], all, {}), { key: "c", typed: true });
  assert.deepEqual(placeOf("10", all[1], all, { c: "10" }), { key: "c", typed: true });
  assert.equal(placeOf("44", all[1], all, {}), null);
  assert.equal(reportPage("[2014] 3 SCR 494"), "494");
  assert.equal(reportPage("2014 SCC 71"), "");
  assert.equal(reportPage(""), "");
});
