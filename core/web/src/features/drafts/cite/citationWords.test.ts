import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { checkedFiles, firstToFix, fixWords, lineParts, lineSentence, occurrence, reasonLines, toFix, wordings, type CitationCheck, type CitationRow, type CitationState } from "./citationWords.ts";
import { copyFacts } from "./copyFacts.ts";

const check = (counts: Partial<Record<CitationState, number>>, more: Partial<CitationCheck> = {}): CitationCheck => {
  const all = { checked: 0, to_check: 0, needs_source: 0, mismatch: 0, ...counts };
  return {
    revision: 1, state: "ok", total: Object.values(all).reduce((a, b) => a + b, 0), counts: all, scanned: 0, rows: [], unused: [],
    truncated: false, ...more,
  };
};
const row = (more: Partial<CitationRow>): CitationRow => ({
  key: "k", state: "checked", reason: "found", kind: "label", paragraph: 1, paragraph_text: "", line: null, find: "", label: "EV-0042",
  title: "", version: 1, page_label: "PDF p. 1", open_url: null, notes: [], cited_as: "", cited_url: null, draft_words: "",
  source_words: "", diff: [], left_out: [], in_brackets: false, negation: false, found_page: null, found_place: "", newer: null,
  scanned: false, not_for_court: false, fixes: [], ...more,
});

describe("the citation line", () => {
  it("names each part there is, and always says who checked", () => {
    const line = lineParts(check({ checked: 3, to_check: 1, needs_source: 1, mismatch: 1 }))!;
    assert.equal(line.total, "6 citations");
    assert.deepEqual(line.parts.map((p) => p.text), ["3 checked by the app", "1 to check", "1 needs a source", "1 quote does not match"]);
    assert.equal(line.short, "6 citations · 3 to look at");
    assert.equal(lineSentence(check({ mismatch: 2, needs_source: 2 })), "4 citations, 2 need a source, 2 quotes do not match");
  });
  it("is one part when all is well, and nothing without citations or while withheld", () => {
    assert.equal(lineSentence(check({ checked: 6 })), "6 citations, all checked by the app");
    assert.equal(lineSentence(check({ checked: 1 })), "1 citation, checked by the app");
    assert.equal(lineParts(check({})), null);
    assert.equal(lineParts(check({}, { state: "withheld", total: null, counts: null })), null);
  });
  it("starts with what is wrong", () => {
    assert.equal(firstToFix(check({ checked: 1, to_check: 1, mismatch: 1 })), "mismatch");
    assert.equal(firstToFix(check({ checked: 1 })), undefined);
  });
});

describe("the rows", () => {
  it("are grouped: wrong, without a source, to check; checked law stays in the table of authorities", () => {
    const rows = [row({ key: "a", state: "to_check" }), row({ key: "b" }), row({ key: "c", state: "mismatch" }), row({ key: "d", kind: "case" })];
    assert.deepEqual(toFix(rows).map((r) => r.key), ["c", "a"]);
    assert.deepEqual(checkedFiles(rows).map((r) => r.key), ["b"]);
  });
  it("say what was found", () => {
    assert.deepEqual(reasonLines(row({})), ["Page found. No quote to compare."]);
    assert.deepEqual(reasonLines(row({ reason: "same_words", scanned: true })), [
      "The quote has the same words as the source.", "Read from a scan. Check the wording by eye."]);
    assert.deepEqual(reasonLines(row({ state: "mismatch", reason: "other_page", found_place: "PDF p. 3" })), ["Found at PDF p. 3, not PDF p. 1."]);
    assert.deepEqual(reasonLines(row({ state: "mismatch", reason: "changed_words", negation: true })), ["A “not”, “never” or “no” differs."]);
    assert.deepEqual(reasonLines(row({ kind: "case", state: "to_check", reason: "notes", notes: ["Pinpoint not verified against the text"] })),
      ["Pinpoint not verified against the text."]);
    assert.deepEqual(reasonLines(row({ state: "to_check", reason: "newer_version", newer: { version: 2, same_words: true, open_url: "/x" } })),
      ["EV-0042 now has version 2. The words are there too."]);
  });
  it("show each wording with only its own differences", () => {
    const r = row({ diff: [{ kind: "same", text: "stop" }, { kind: "yours", text: "today" }, { kind: "source", text: "now" }] });
    assert.deepEqual(wordings(r).draft.map((p) => p.text), ["stop", "today"]);
    assert.deepEqual(wordings(r).source.map((p) => p.text), ["stop", "now"]);
  });
  it("find the right one of several equal places", () => {
    const rows = ["1", "2", "3"].map((key) => row({ key, find: "[source needed]" }));
    rows.splice(1, 0, row({ key: "x", find: "EV-0042 p. 1" }));
    assert.equal(occurrence(rows, rows[3]), 2);
    assert.equal(occurrence(rows, rows[1]), 0);
  });
});

describe("the buttons that change the draft", () => {
  it("say what will be put in", () => {
    assert.equal(fixWords(row({ found_place: "PDF p. 3" }), "use_page"), "Change to p. 3");
    assert.equal(fixWords(row({}), "use_source_words"), "Use the source’s words");
    assert.equal(fixWords(row({ state: "needs_source" }), "set_source"), "Choose a source");
  });
});

describe("before a copy is made", () => {
  const settled = { loading: false, failed: false };
  const said = (c: CitationCheck | undefined, asked = settled, revision = 1) => copyFacts(c, revision, asked).map((f) => `${f.state}: ${f.title}`);
  it("says nothing when nothing is open", () => {
    assert.deepEqual(said(check({ checked: 3 })), []);
    assert.deepEqual(said(check({})), []);
  });
  it("lists what is open, and what could not be compared as not checked", () => {
    const rows = [row({ state: "to_check", reason: "no_text" }), row({ state: "to_check", reason: "notes" })];
    assert.deepEqual(said(check({ checked: 3, to_check: 2, needs_source: 1, mismatch: 2 }, { rows })), [
      "look: 2 quotes do not match", "look: 1 needs a source", "check: 1 to check", "check: Not checked: 1 citation", "ready: 3 checked by the app"]);
    assert.deepEqual(said(check({ checked: 1 }, { truncated: true })), ["check: Not checked: the rest of the draft", "ready: 1 checked by the app"]);
  });
  it("says not checked when there is no answer for this revision", () => {
    const withheld = check({}, { state: "withheld", total: null, counts: null });
    for (const facts of [said(undefined, { loading: false, failed: true }), said(undefined, { loading: true, failed: false }), said(withheld),
      said(check({ checked: 1 }), settled, 2)]) assert.deepEqual(facts, ["check: Not checked"]);
  });
});
