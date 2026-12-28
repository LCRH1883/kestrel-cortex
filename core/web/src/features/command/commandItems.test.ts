import assert from "node:assert/strict";
import test from "node:test";
import { ALL_PLACES } from "@caseorg/ui/shell/navPlaces.ts";
import { goTo, kindWord, matchActions, topResults, matchScore, navTargets, searchHref, type Action } from "./commandItems.ts";

test("every query word must start a word of the label or its extra words", () => {
  assert.equal(matchScore("chro", "Chronology"), 3);
  assert.equal(matchScore("chronology", "Chronology"), 4);
  assert.equal(matchScore("legis", "Law → Legislation"), 3);
  assert.equal(matchScore("case law", "Law → Case law"), 4);
  assert.equal(matchScore("system", "Settings → System health"), 3);
  assert.equal(matchScore("health", "Settings → System health"), 2);
  assert.equal(matchScore("chats", "Evidence → Files", "Files, emails and chats that are evidence"), 1);
  assert.equal(matchScore("hronology", "Chronology"), 0);
  assert.equal(matchScore("court law", "Law → Case law", "decisions"), 0);
  assert.equal(matchScore("", "Chronology"), 0);
});

test("every sidebar screen can be reached by name, and case screens need a case", () => {
  const withCase = navTargets(ALL_PLACES, "C1");
  const labels = withCase.map((t) => t.label);
  for (const l of ["Overview → Home", "Evidence → Chats", "Court case → Lawyers", "Chronology → Timeline", "Claims & proof → Missing evidence", "Law → Legislation", "Settings → System health"]) {
    assert.ok(labels.includes(l), l);
  }
  assert.equal(withCase.find((t) => t.label === "Evidence → Chats")?.to, "/c/C1/chats");
  const noCase = navTargets(ALL_PLACES, undefined).map((t) => t.label);
  assert.ok(noCase.includes("Settings → Settings"));
  assert.ok(!noCase.includes("Evidence → Email"));
  assert.ok(!noCase.includes("People → Everyone"));
  assert.ok(!noCase.includes("Chronology → Timeline"));
});

test("go-to ranks a label that starts with the query first and stays empty for no query", () => {
  const targets = navTargets(ALL_PLACES, "C1");
  assert.equal(goTo("evidence email", targets)[0].to, "/c/C1/evidence-emails");
  assert.equal(goTo("email", targets)[0].label, "Evidence → Email");
  assert.ok(goTo("emails", targets).some(t => t.label === "Evidence → Email"));
  assert.equal(goTo("chats", targets)[0].label, "Evidence → Chats");
  assert.equal(goTo("legislation", targets)[0].label, "Law → Legislation");
  // The old names still find their screens.
  assert.ok(goTo("gaps", targets).some((t) => t.label === "Claims & proof → Missing evidence"));
  assert.ok(goTo("court documents", targets).some((t) => t.label === "Court case → Documents"));
  assert.equal(goTo("health", targets)[0].label, "Settings → System health");
  assert.equal(goTo("chronology", targets)[0].label, "Chronology → List");
  assert.equal(goTo("matrix", targets)[0].label, "Claims & proof → Issue matrix");
  assert.deepEqual(goTo("", targets), []);
  assert.deepEqual(goTo("zzzz", targets), []);
});

test("actions: all usable ones for an empty query, matching ones otherwise", () => {
  const actions: Action[] = [
    { key: "add", label: "Add files…", words: "import upload email chat" },
    { key: "start", label: "Start a case…", words: "new create" },
    { key: "ai", label: "Ask AI about this case…", words: "question", needsCase: true },
  ];
  assert.deepEqual(matchActions("", actions, true).map((a) => a.key), ["add", "start", "ai"]);
  assert.deepEqual(matchActions("", actions, false).map((a) => a.key), ["add", "start"]);
  assert.deepEqual(matchActions("new case", actions, true).map((a) => a.key), ["start"]);
  assert.deepEqual(matchActions("import", actions, true).map((a) => a.key), ["add"]);
});

test("result kinds read as one word and the full search keeps the page's settings", () => {
  assert.equal(kindWord("evidence_passage"), "Evidence");
  assert.equal(kindWord("evidence_passage", "correspondence"), "Correspondence");
  assert.equal(kindWord("pleading_paragraph"), "Court document");
  assert.equal(kindWord("analysis_term"), "Analysis term");
  assert.equal(searchHref("C1", " late delivery ", null), "/c/C1/search?q=late+delivery");
  assert.equal(searchHref("C1", "x", "?q=old&mode=exact&page=3"), "/c/C1/search?q=x&mode=exact");
});

test("top results show each item once", () => {
  const r = (label: string | null, url: string) => ({ label, url });
  const out = topResults([r("EV-1", "/a"), r("EV-1", "/b"), r(null, "/c"), r(null, "/c"), r("EV-2", "/d"), r("EV-3", "/e")], 3);
  assert.deepEqual(out.map((x) => x.url), ["/a", "/c", "/d"]);
});
