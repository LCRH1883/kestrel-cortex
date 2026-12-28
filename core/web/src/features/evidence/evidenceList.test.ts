import assert from "node:assert/strict";
import test from "node:test";
import { addresses, previewWarning, selectionKey, threadRows } from "./evidenceEmail.ts";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { activeView, legacyKey, legacyKeys, nameTaken, readLegacyViews, sameDefinition, viewDefinition, viewParams, type SavedView } from "./savedViews.ts";
import {
  connectedRows, evidencePage, evidenceResults, evidenceSide, linkChoices, linkPatch, linkPlan, matchesText, pickedEvidence,
  sharingOutcome, sideRows, sortRows, viewCount, withoutEvidence, type Coding,
} from "./evidenceList.ts";

function row(label: string, fields: Partial<EvidenceRow> = {}): EvidenceRow {
  return { label, title: "A scan", received_from: "Records office", version: null, version_count: 0,
    received_on: null, created_at: "", kind: null, ...fields };
}

test("the link picker skips the current item, existing links and other areas", () => {
  const rows = [row("source"), row("linked"), row("other", { area: "correspondence" }), row("new")];
  assert.deepEqual(linkChoices(rows, "source", ["linked"], " NEW "), [rows[3]]);
  assert.deepEqual(linkChoices(rows, "source", ["linked"], ""), [rows[3]]);
  assert.deepEqual(linkChoices(rows, "source", ["linked", "new"], ""), []);
});

test("list and picker search use source, file name and title without matching missing fields", () => {
  const file = row("item", { version: { original_name: "Ledger.pdf" } as EvidenceRow["version"] });
  for (const query of ["Office", "scan", "ledger", "item"]) assert.ok(matchesText(file, query));
  assert.ok(!matchesText(row("item"), "undefined"));
});

test("moving or trashing a file clears its links without disturbing other pairs", () => {
  const rows = [row("a", { related_labels: ["b", "c"] }), row("b"), row("c", { related_labels: ["a"] })];
  assert.deepEqual(withoutEvidence(rows, "b"), [row("a", { related_labels: ["c"] }), rows[2]]);
  assert.deepEqual(rows[0].related_labels, ["b", "c"]);
});

test("direct links reveal the selected item's view and page", () => {
  const rows = Array.from({ length: 203 }, (_, i) => row(String(i + 1)));
  assert.equal(evidencePage(rows, "100", null), 1);
  assert.equal(evidencePage(rows, "101", "1"), 2);
  assert.equal(evidencePage(rows, undefined, "99"), 3);
  assert.equal(evidencePage([], undefined, "-2"), 1);
  const flagged = row("private", { flags: [{ code: "privilege_asserted", label: "Private" }] });
  assert.equal(evidenceSide(null, flagged), "privileged");
  assert.equal(evidenceSide("all", flagged), "all");
  assert.equal(evidenceSide("court", flagged), "privileged");
  assert.equal(evidenceSide("privileged", rows[0]), "court");
  assert.equal(evidenceSide(null, rows[0]), "court");
});

test("a partial or duplicate share never reports unconditional success", () => {
  const shared = { used: ["a"], sent: [{ from_label: "a", to_label: "EV-0004", title: "" }], already: [], missing: [], warnings: {} };
  assert.equal(sharingOutcome(shared, "C2").level, "success");
  assert.equal(sharingOutcome({ ...shared, used: [], sent: [], already: ["a"] }, "C2").level, "info");
  const partial = sharingOutcome({ ...shared, already: ["b"], missing: ["c"] }, "C2");
  assert.equal(partial.level, "warning");
  assert.match(partial.text, /Copied a → EV-0004 in C2/);
  assert.match(partial.text, /b was already available in C2/);
  assert.match(partial.text, /Unavailable in this case — c/);
  assert.equal(sharingOutcome({ ...shared, warnings: { a: ["Check restrictions"] } }, "C2").level, "warning");
});

test("selection retains click order across filters and checks both directions for an existing link", () => {
  const a = row("a", { related_labels: ["b"] });
  const b = row("b");
  const rows = [a, b, row("other", { area: "correspondence" })];
  assert.deepEqual(pickedEvidence(rows, ["b", "removed", "other", "a", "a"]), { picked: [b, a], linked: true });
  assert.deepEqual(pickedEvidence(rows, ["a", "b"]), { picked: [a, b], linked: true });
  assert.equal(pickedEvidence([a, b, row("c")], ["a", "b", "c"]).linked, false);
  assert.deepEqual(pickedEvidence([b], ["a", "b"]), { picked: [b], linked: false });
});

test("choosing a different common file recomputes only the missing links", () => {
  const rows = [row("a", { related_labels: ["b"] }), row("b"), row("c", { related_labels: ["a"] })];
  const fromA = linkPlan(rows, "a");
  assert.deepEqual(fromA.targets, []);
  assert.deepEqual([...fromA.existing], ["b", "c"]);
  assert.deepEqual(linkPlan(rows, "b").targets, ["c"]);
  assert.deepEqual(linkPlan(rows, "c").targets, ["b"]);
  assert.deepEqual(linkPlan(rows, "gone").targets, []);
});

test("a batch updates both directions and never connects the neighbours to each other", () => {
  const rows = [row("a"), row("b", { related_labels: ["d"] }), row("c"), row("d", { related_labels: ["b"] })];
  const patch = linkPatch("a", ["b", "c", "b"], false);
  const linked = rows.map(patch);
  assert.deepEqual(linked.map((r) => r.related_labels), [["b", "c"], ["a", "d"], ["a"], ["b"]]);
  assert.deepEqual(linked.map(patch), linked);
  assert.deepEqual(linked.map(linkPatch("b", ["a"], true)).map((r) => r.related_labels),
    [["c"], ["d"], ["a"], ["b"]]);
  assert.equal(linked[3], rows[3]);
  assert.deepEqual(rows[1].related_labels, ["d"]);
});

test("show together keeps the chosen record first, respects the view and never follows indirect links", () => {
  const a = row("a", { related_labels: ["b", "c"] });
  const b = row("b", { related_labels: ["a", "hidden"] });
  const c = row("c", { related_labels: ["a"] });
  assert.deepEqual(connectedRows([a, b, c], b), [b, a]);
  assert.deepEqual(connectedRows([c, a], b), [a]);
  assert.deepEqual(connectedRows([a, b, c], undefined), []);
  assert.deepEqual(connectedRows([a, row("solo")], row("solo")), [row("solo")]);
});

const noFilters = { related: null, filter: "", flagFilter: "", kind: "", processing: "", linked: false };

test("facet counts stay inside the group, current view and search, including missing source recovery", () => {
  const source = row("main", { kind: "pdf", related_labels: ["b", "c", "hidden"] });
  const b = row("b", { kind: "pdf", related_labels: ["main"] });
  const c = row("c", { kind: "image", title: "Photo", related_labels: ["main"] });
  const other = row("other", { kind: "email", related_labels: ["hidden"] });
  const view = [other, b, c, source];
  const group = { ...noFilters, related: source.label, source, filter: "SCAN" };
  const results = evidenceResults(view, group);
  assert.deepEqual(results.rows, [source, b]);
  assert.deepEqual(results.kinds, [["pdf", 2]]);
  assert.equal(results.linkedCount, 2);
  assert.equal(results.flagCount("none"), 2);
  assert.equal(evidenceResults([other, b, c], group).linkedCount, 1);
  const unavailable = evidenceResults(view, { ...group, source: undefined });
  assert.deepEqual(unavailable.rows, []);
  assert.deepEqual(unavailable.kinds, []);
  assert.equal(unavailable.linkedCount, 0);
  assert.equal(unavailable.flagCount("none"), 0);
});

test("each facet offers alternatives matching all other filters, counting a flagged file only once", () => {
  const version = (status: string) => ({ extraction: { status } }) as EvidenceRow["version"];
  const flagged = { flags: [{ code: "a", label: "A" }, { code: "b", label: "B" }] };
  const pdf = { kind: "pdf", related_labels: ["a"], version: version("ready") };
  const files = [
    row("a", { ...pdf, ...flagged, related_labels: ["b", "c", "d", "e", "f", "g"] }),
    row("b", { ...pdf, ...flagged, kind: "image" }),
    row("c", { ...pdf, ...flagged, version: version("pending") }),
    row("d", { ...pdf, ...flagged, version: version("running") }),
    row("e", pdf),
    row("f", { ...pdf, ...flagged, version: null }),
    row("g", { ...pdf, ...flagged, kind: "image", version: version("pending") }),
    row("h", { ...pdf, ...flagged, related_labels: [] }),
  ];
  const filters = { ...noFilters, kind: "pdf", processing: "ready", flagFilter: "a,b", linked: true };
  const results = evidenceResults(files, filters);
  assert.deepEqual(results.rows, [files[0]]);
  assert.equal(results.linkedCount, 1);
  assert.equal(results.flagCount("a,b"), 1);
  assert.equal(results.flagCount("any"), 1);
  assert.equal(results.flagCount("none"), 1);
  assert.deepEqual(results.kinds, [["pdf", 1], ["image", 1]]);
  assert.equal(results.processingCount("working"), 2);
  assert.equal(results.processingCount("ready"), 1);
  assert.equal(results.processingCount("failed"), 0);
  assert.equal(evidenceResults(files, { ...filters, linked: false }).rows.length, 2);
  const empty = evidenceResults(files, { ...filters, kind: "email" });
  assert.deepEqual(empty.rows, []);
  assert.deepEqual(empty.kinds, [["pdf", 1], ["image", 1], ["email", 0]]);
  assert.equal(empty.processingCount("working"), 0);
});

test("saved views keep list filters only, never a page, item, tab or arbitrary route", () => {
  const params = new URLSearchParams("view=all&page=4&q=++City+&flag=restricted&kind=pdf&related=A&tab=uses&linked=1&processing=ready&url=/settings&saved=9");
  const definition = viewDefinition("privileged", params);
  assert.deepEqual(definition, { side: "privileged", q: "City", kind: "pdf", flag: "restricted", processing: "ready", related: "A", linked: true });
  const view: SavedView = { id: 7, name: "Records", definition, revision: 1, updated_at: "", unavailable: [] };
  assert.equal(viewParams(view).toString(), "view=privileged&q=City&kind=pdf&flag=restricted&processing=ready&related=A&linked=1&saved=7");
  assert.ok(sameDefinition(definition, { ...definition }));
  assert.ok(!sameDefinition(definition, { ...definition, linked: undefined }));
  assert.ok(sameDefinition({ side: "all", q: "" } as never, { side: "all" }));
});

test("the open view is the one with these filters, or the one they were changed from", () => {
  const a: SavedView = { id: 1, name: "Letters", definition: { side: "all", q: "letter" }, revision: 1, updated_at: "", unavailable: [] };
  const b: SavedView = { ...a, id: 2, name: "Photos", definition: { side: "all", kind: "image" } };
  assert.deepEqual(activeView([a, b], { side: "all", kind: "image" }, "1"), { current: b, changedFrom: undefined });
  assert.deepEqual(activeView([a, b], { side: "court", q: "letter" }, "1"), { current: undefined, changedFrom: a });
  assert.deepEqual(activeView([a, b], { side: "court" }, null), { current: undefined, changedFrom: undefined });
  assert.ok(nameTaken([a, b], " letters "));
  assert.ok(!nameTaken([a, b], "Letters", 1));
});

test("views kept in a browser are found per person and case, and read defensively", () => {
  const keys = [legacyKey("user", "A"), legacyKey("user", "B:1"), legacyKey("other", "A"), "caseorg:evidence:views:{bad", "unrelated"];
  assert.deepEqual([...legacyKeys(keys, "user")], [["A", keys[0]], ["B:1", keys[1]]]);
  assert.notEqual(legacyKey("a:b", "c"), legacyKey("a", "b:c"));
  assert.deepEqual(readLegacyViews(JSON.stringify([
    { name: " Records ", filters: "view=all&q=x" }, { name: " ", filters: "view=all" }, null, { name: "No filters" },
  ])), [{ name: "Records", filters: "view=all&q=x" }]);
  for (const bad of [null, "invalid", "{}"]) assert.deepEqual(readLegacyViews(bad), []);
});

test("a relationship reads from either end, survives a batch duplicate and is removed with its file", () => {
  const rows = [row("a"), row("b"), row("c")];
  const linked = rows.map(linkPatch("a", ["b"], false, "supports"));
  assert.deepEqual(linked.map((r) => r.related_types), [{ b: "supports" }, { a: "supported_by" }, undefined]);
  const batch = linked.map(linkPatch("b", ["a", "c"], false, "attachment", ["a"]));
  assert.deepEqual(batch.map((r) => r.related_types), [
    { b: "supports" }, { a: "supported_by", c: "attachment" }, { b: "has_attachment" },
  ]);
  const edited = batch.map(linkPatch("c", ["b"], false, "contradicts"));
  assert.deepEqual(edited[1].related_types, { a: "supported_by", c: "contradicts" });
  assert.deepEqual(edited[2].related_types, { b: "contradicts" });
  assert.deepEqual(edited.map(linkPatch("b", ["c"], true))[1].related_types, { a: "supported_by" });
  assert.deepEqual(withoutEvidence(edited, "b").map((r) => r.related_types), [{}, {}]);
  assert.deepEqual(linked[1].related_types, { a: "supported_by" });
});

test("tag and relevance filter the list and each count previews only its own change", () => {
  const rows = [row("EV-1", { kind: "pdf" }), row("EV-2", { kind: "pdf" }), row("EV-3", { kind: "image" })];
  const coding: Coding = {
    "EV-1": { tags: ["Invoices"], relevance: "relevant" },
    "EV-2": { tags: ["Invoices", "Site"], relevance: "unreviewed" },
    "EV-3": { tags: ["Site"], relevance: "relevant" },
  };
  const base = { related: null, filter: "", flagFilter: "", kind: "", processing: "", linked: false, coding };
  const byTag = evidenceResults(rows, { ...base, tag: "Invoices" });
  assert.deepEqual(byTag.rows.map((r) => r.label), ["EV-1", "EV-2"]);
  assert.deepEqual(byTag.tags, [["Invoices", 2], ["Site", 2]]); // switching tag keeps the other filters only
  assert.equal(byTag.relevanceCount("relevant"), 1);
  const both = evidenceResults(rows, { ...base, tag: "Invoices", relevance: "relevant", kind: "pdf" });
  assert.deepEqual(both.rows.map((r) => r.label), ["EV-1"]);
  assert.deepEqual(both.kinds, [["pdf", 1]]);
  assert.equal(both.relevanceCount("unreviewed"), 1);
  // A tag that matches nothing stays listed so it can be turned off.
  assert.deepEqual(evidenceResults(rows, { ...base, tag: "Gone" }).tags.find(([n]) => n === "Gone"), ["Gone", 0]);
  // Before tags and relevance load, a filter on them shows nothing rather than everything.
  assert.deepEqual(evidenceResults(rows, { ...base, coding: undefined, relevance: "relevant" }).rows, []);
  assert.equal(evidenceResults(rows, { ...base, coding: undefined }).rows.length, 3);
});

test("the list order is stable, keeps undated items last and keeps a group's file first", () => {
  const rows = [
    row("EV-10", { title: "beta", received_on: "2024-05-01", created_at: "2026-01-02T00:00:00Z" }),
    row("EV-2", { title: "Alpha", received_on: null, created_at: "2026-03-01T00:00:00Z" }),
    row("EV-3", { title: "gamma", received_on: "2024-06-01", created_at: "2026-01-01T00:00:00Z" }),
  ];
  const labels = (sorted: EvidenceRow[]) => sorted.map((r) => r.label);
  assert.deepEqual(labels(sortRows(rows, "received")), ["EV-3", "EV-10", "EV-2"]);
  assert.deepEqual(labels(sortRows(rows, "added")), ["EV-2", "EV-10", "EV-3"]);
  assert.deepEqual(labels(sortRows(rows, "title")), ["EV-2", "EV-10", "EV-3"]);
  assert.equal(sortRows(rows, undefined), rows);
  assert.deepEqual(labels(sortRows(rows, "received", "EV-2")), ["EV-2", "EV-3", "EV-10"]);
});

test("saved views keep tag, relevance and a chosen order, but not the default order", () => {
  const params = new URLSearchParams("tag=Invoices&relevance=relevant&sort=received&page=2");
  assert.deepEqual(viewDefinition("all", params), { side: "all", tag: "Invoices", relevance: "relevant", sort: "received" });
  assert.deepEqual(viewDefinition("all", new URLSearchParams("sort=label")), { side: "all" });
  const view: SavedView = { id: 4, name: "R", definition: { side: "all", tag: "Invoices", sort: "title" }, revision: 1,
    updated_at: "", unavailable: [] };
  assert.equal(viewParams(view).toString(), "view=all&tag=Invoices&sort=title&saved=4");
});


test("thread grouping preserves sorted order and never merges unrelated emails with the same subject", () => {
  const rows = ["a", "b", "a", "c", "b"].map((thread_id, i) => ({ thread_id, i, subject: "Agenda" }));
  assert.deepEqual(threadRows(rows, true).map(r => r.i), [0, 2, 1, 4, 3]);
  assert.equal(threadRows(rows, false), rows);
  assert.notEqual(selectionKey({ label: "EV-1", version: 1 }), selectionKey({ label: "EV-1", version: 2 }));
});

test("inbox addresses avoid duplicate display names", () => {
  assert.equal(addresses([{ display_name: "team@example.org", address: "team@example.org" }]), "team@example.org");
  assert.equal(addresses([{ display_name: "Pat", address: "pat@example.org" }]), "Pat <pat@example.org>");
});

test("email previews identify partial, blocked and unsupported messages", () => {
  assert.equal(previewWarning("parsed"), "");
  assert.match(previewWarning("partial"), /incomplete/);
  assert.match(previewWarning("blocked"), /blocked/);
  assert.match(previewWarning("unsupported"), /format/);
  assert.match(previewWarning("failed"), /original/);
});

test("a saved view's tab count applies its side and filters to the whole case", () => {
  const privileged = { flags: [{ code: "privilege_asserted", label: "Privileged" }] };
  const files = [row("a", { kind: "pdf" }), row("b", { kind: "pdf", ...privileged }), row("c", { kind: "email" })];
  assert.equal(sideRows(files, "court").length, 2);
  assert.equal(sideRows(files, "privileged").length, 1);
  assert.equal(viewCount(files, { side: "all", kind: "pdf" }), 2);
  assert.equal(viewCount(files, { side: "court", kind: "pdf" }), 1);
  // Tags and relevance need the coding; until it loads the count is unknown, not zero.
  assert.equal(viewCount(files, { side: "all", tag: "key" }), undefined);
  const coding: Coding = { a: { tags: ["key"], relevance: "hot" } };
  assert.equal(viewCount(files, { side: "all", tag: "key" }, coding), 1);
});
