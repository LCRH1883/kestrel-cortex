import assert from "node:assert/strict";
import test from "node:test";
import { passageText, shortCitation, shortWhere, shownWords } from "./cite.ts";

test("copy citation gives the quote and a short page reference", () => {
  assert.equal(shortCitation({ label: "EV-0012", quote: "Both boxes are still at Pier 7.", page_start: 2, page_end: 2 }),
    "“Both boxes are still at Pier 7.” (EV-0012 p. 2)");
  assert.equal(shortWhere({ label: "EV-1", page_start: 2, page_end: 3 }), "pp. 2–3");
});

test("whitespace in the quote is collapsed and OCR text is said", () => {
  assert.equal(shortCitation({ label: "EV-7", quote: "line one\n  line two", page_start: 4, origin: "ocr" }),
    "“line one line two” (EV-7 p. 4, OCR text)");
});

test("sources without pages use their own locator, and a region uses its description", () => {
  assert.equal(shortCitation({ label: "EV-9", quote: "Hi", locator_label: "lines 3–4" }), "“Hi” (EV-9, lines 3–4)");
  assert.equal(shortCitation({ label: "EV-9", description: "Signature block", page_start: 1, locator_label: "PDF p. 1" }),
    "“Signature block” (EV-9 p. 1)");
  assert.equal(shortCitation({ label: "EV-9", quote: "x" }), "“x” (EV-9)");
});

test("words of a recording are said to come from its transcript", () => {
  const moment = { label: "EV-7", kind: "media", origin: "transcription", locator_label: "0:06.0–0:14.5" };
  assert.equal(shortCitation({ ...moment, quote: "the heron landed" }),
    "“the heron landed” (EV-7, 0:06.0–0:14.5, recording's transcript)");
  assert.equal(shortCitation({ ...moment, description: "A door closes" }), "“A door closes” (EV-7, 0:06.0–0:14.5)");
});

test("transcript lines are cited by page and line, not by the page of the stored text", () => {
  assert.equal(shortCitation({ label: "EV-3", quote: "Yes.", page_start: 2, page_end: 2, locator_label: "TR-0002 45:4" }),
    "“Yes.” (EV-3, TR-0002 45:4)");
});

test("a passage to choose shows its words on one line, and a transcript's without the file's line numbers", () => {
  assert.equal(shownWords({ quote: "Q. What did you tell her?\n   4   A. I said no.", words: "Q. What did you tell her?\nA. I said no." }),
    "Q. What did you tell her? A. I said no.");
  assert.equal(shownWords({ quote: "Both boxes\nare here." }), "Both boxes are here.");
  assert.equal(shownWords({ quote: "Both boxes are here." }, 10), "Both boxes…");
  assert.equal(shownWords({ quote: "" }), "");
});

test("a panel keeps the lines of a passage, and a citation always quotes the text as stored", () => {
  const line = { label: "EV-3", quote: "Yes.\n   4   No.", words: "Yes.\nNo.", locator_label: "TR-0002 45:3–45:4" };
  assert.equal(passageText(line), "Yes.\nNo.");
  assert.equal(shortCitation(line), "“Yes. 4 No.” (EV-3, TR-0002 45:3–45:4)");
  assert.equal(passageText({ quote: "", description: "Signature block" }), "Signature block");
});
