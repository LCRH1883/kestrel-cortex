import assert from "node:assert/strict";
import test from "node:test";
import { openLabel, placeText, splitLabel } from "./searchWords.ts";
import { KIND_GROUPS, chosenPlace, foundAgain, kindRows, placedCounts, resultGroups, toggleKinds } from "./searchKinds.ts";

const label = (k: string) => `L:${k}`;

test("each server kind belongs to at most one group", () => {
  const all = KIND_GROUPS.flatMap((g) => g.kinds);
  assert.equal(new Set(all).size, all.length);
});

test("groups add up their kinds' counts and tick only when all their kinds are chosen", () => {
  const rows = kindRows(placedCounts({ evidence_passage: 4, evidence_item: 2, claim: 1, proposition: 3 }), ["claim", "proposition"], label);
  const by = (key: string) => rows.find((r) => r.key === key)!;
  assert.equal(by("evidence").count, 6);
  assert.equal(by("claims").count, 4);
  assert.equal(by("claims").checked, false);
  assert.equal(by("evidence").checked, false);
  assert.equal(by("law").count, 0);
  const all = kindRows({}, KIND_GROUPS.find((g) => g.key === "claims")!.kinds, label);
  assert.equal(all.find((r) => r.key === "claims")!.checked, true);
});

test("kinds no group holds still get a row; people only for similar spelling", () => {
  const rows = kindRows({ new_kind: 2 }, ["other_kind"], label);
  assert.deepEqual(rows.slice(-2).map((r) => [r.key, r.label, r.count]), [["new_kind", "L:new_kind", 2], ["other_kind", "L:other_kind", 0]]);
  assert.equal(rows.some((r) => r.key === "people"), false);
  assert.equal(kindRows({ person: 1 }, [], label, true).find((r) => r.key === "people")!.count, 1);
  assert.equal(kindRows({ person: 1 }, [], label).some((r) => r.key === "person"), false);
});

test("ticking adds a group's kinds once; unticking removes only them", () => {
  const claims = KIND_GROUPS.find((g) => g.key === "claims")!;
  const on = toggleKinds(["claim", "draft"], claims, true);
  assert.equal(on.filter((k) => k === "claim").length, 1);
  assert.ok(claims.kinds.every((k) => on.includes(k)));
  assert.deepEqual(toggleKinds(on, claims, false), ["draft"]);
});

test("every kind the server's search providers register has a place", () => {
  const providers = ["analysis_term", "application", "approved_snippet", "argument", "authority", "case_document",
    "chat_transcript", "correspondence", "event", "incident", "inference", "legislation", "proposition", "task"];
  const grouped = new Set(KIND_GROUPS.flatMap((g) => g.kinds));
  assert.deepEqual(providers.filter((k) => !grouped.has(k)), []);
});

test("results sit under one heading per place, in the order of their best result; an explicit sort has no headings", () => {
  const rows = [{ kind: "claim", title: "A" }, { kind: "event", title: "B" }, { kind: "proposition", title: "C" }, { kind: "odd", title: "D" }];
  assert.deepEqual(resultGroups(rows, true), [{ place: null, rows }]);
  const groups = resultGroups(rows, false, label);
  assert.deepEqual(groups.map((g) => [g.place?.label, g.rows.map((r) => r.title)]),
    [["Claims & proof", ["A", "C"]], ["Chronology", ["B"]], ["L:odd", ["D"]]]);
  assert.deepEqual(resultGroups([], true), []);
});

test("letters stand under Correspondence, not Evidence", () => {
  const counts = placedCounts({ evidence_passage: 5, evidence_item: 1, correspondence: 2 }, { "evidence_passage.correspondence": 3 });
  const by = (key: string) => kindRows(counts, [], label).find((r) => r.key === key)!.count;
  assert.deepEqual([by("evidence"), by("correspondence")], [3, 5]);
  const rows = [
    { kind: "evidence_passage", area: "correspondence", id: 1 }, { kind: "evidence_passage", area: "", id: 2 },
    { kind: "correspondence", id: 3 }, { kind: "evidence_item", area: "court_documents", id: 4 },
  ];
  assert.deepEqual(resultGroups(rows, false).map((g) => [g.place?.label, g.rows.map((r) => r.id)]),
    [["Correspondence", [1, 3]], ["Evidence", [2, 4]]]);
});

test("an older link to every passage still names itself and adds no row", () => {
  assert.equal(kindRows({}, ["evidence_passage"], label).some((r) => r.key === "evidence_passage"), false);
});

test("the Type menu names everything, one place, or several", () => {
  const claims = KIND_GROUPS.find((g) => g.key === "claims")!.kinds;
  const pick = (kinds: string[]) => chosenPlace(kinds, kindRows({}, kinds, label));
  assert.equal(pick([]), "");
  assert.equal(pick(claims), "claims");
  assert.equal(pick([...claims, "task"]), "several");
  assert.equal(pick(["evidence_passage"]), "several");
});

test("words marked in the excerpt are marked in the whole passage, by whole characters", () => {
  assert.deepEqual(foundAgain("\u{1F600} Late delivery. late (again)", "\u2026Late", [[1, 5]]), [[2, 6], [17, 21]]);
  assert.deepEqual(foundAgain("a (b) c", "(b)", [[0, 3]]), [[2, 5]]);
  assert.deepEqual(foundAgain("text", "text", []), []);
});

test("a label at the start of a title is told apart from the title", () => {
  assert.deepEqual(splitLabel("INC-1 · Balcony work stopped"), ["INC-1", "Balcony work stopped"]);
  assert.deepEqual(splitLabel("P7 · A · B"), ["P7", "A · B"]);
  assert.deepEqual(splitLabel("May 2024 · Notes"), ["", "May 2024 · Notes"]);
});

test("a passage in a transcript is placed by page and line, and opens the transcript", () => {
  const hit = (locator: object, url: string) => ({ kind: "evidence_passage", page: 2, locator, url }) as never;
  const line = hit({ kind: "transcript", page: 2, label: "TR-0002 45:4" }, "/c/C1/transcripts?t=2&at=45:4");
  assert.deepEqual([placeText(line), openLabel(line)], ["TR-0002 45:4", "Open transcript"]);
  const page = hit({ kind: "pdf_page", page: 2 }, "/c/C1/read/EV-1?v=1&page=2");
  assert.deepEqual([placeText(page), openLabel(page)], ["Page 2", "Open in reader"]);
});
