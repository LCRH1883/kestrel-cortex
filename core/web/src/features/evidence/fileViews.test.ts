import assert from "node:assert/strict";
import test from "node:test";
import type { EvidenceRow } from "@caseorg/api-client/api";
import {
  ALL_FILES, READING_TABS, fileTabKey, fileTabPatch, fileView, isDated, matchesFileView, privilegeAfter, readingState, shownUploads, uploadName,
} from "./fileViews.ts";
import { evidenceResults, viewCount } from "./evidenceList.ts";
import { viewDefinition, viewParams, sameDefinition, type SavedView } from "./savedViews.ts";

function row(label: string, fields: Partial<EvidenceRow> = {}): EvidenceRow {
  return { label, title: "A scan", received_from: "", version: null, version_count: 0, received_on: null,
    created_at: "", kind: "pdf", ...fields };
}

const progress = new Map([
  ["EV-1", { pages_seen: 2, complete: false }],
  ["EV-2", { pages_seen: 4, complete: true }],
  ["EV-5", { pages_seen: 0, complete: false }],
]);
const up = (id: number, created_at: string, source_type = "upload") => ({ id, created_at, source_type });
const rows = [
  row("EV-1", { upload: up(1, "2026-11-01T09:00:00Z") }),
  row("EV-2", { upload: up(1, "2026-11-01T09:00:00Z"), document_date: "2025-01-02" }),
  row("EV-3", { upload: up(2, "2026-12-01T09:00:00Z"), details: { document_date: "2025-03-04" } as EvidenceRow["details"] }),
  row("EV-4"),
  row("EV-5"),
];

test("the reading tabs are named apart from the relevance value Not reviewed", () => {
  assert.deepEqual(READING_TABS.map((t) => t.label), ["Not read", "Part-read", "No date yet"]);
  assert.ok(!READING_TABS.some((t) => t.label === "Not reviewed"));
});

test("reading state: nothing seen is not reviewed, some pages is part-read", () => {
  assert.equal(readingState(progress, "EV-1"), "part_read");
  assert.equal(readingState(progress, "EV-2"), "complete");
  assert.equal(readingState(progress, "EV-4"), "unreviewed");
  assert.equal(readingState(progress, "EV-5"), "unreviewed");
  assert.equal(readingState(undefined, "EV-1"), "unreviewed");
});

test("a date counts whether the user gave it or the message has one", () => {
  assert.deepEqual(rows.map(isDated), [false, true, true, false, false]);
});

test("each tab narrows the list the same way the server does", () => {
  const labels = (view: object) => rows.filter((r) => matchesFileView(r, view, progress)).map((r) => r.label);
  assert.deepEqual(labels({}), ["EV-1", "EV-2", "EV-3", "EV-4", "EV-5"]);
  assert.deepEqual(labels({ reading: "unreviewed" }), ["EV-3", "EV-4", "EV-5"]);
  assert.deepEqual(labels({ reading: "part_read" }), ["EV-1"]);
  assert.deepEqual(labels({ undated: true }), ["EV-1", "EV-4", "EV-5"]);
  assert.deepEqual(labels({ upload: 1 }), ["EV-1", "EV-2"]);
});

test("the URL names one tab; mixed or older uploads name none", () => {
  const p = (q: string) => fileView(new URLSearchParams(q));
  assert.deepEqual(p("reading=part_read&undated=1&upload=7"), { reading: "part_read", undated: true, upload: 7 });
  assert.deepEqual(p("reading=done&undated=yes&upload=x"), {});
  assert.equal(fileTabKey({}, []), ALL_FILES);
  assert.equal(fileTabKey({ reading: "unreviewed" }, []), "unreviewed");
  assert.equal(fileTabKey({ undated: true }, []), "undated");
  assert.equal(fileTabKey({ upload: 7 }, [7, 6]), "upload:7");
  assert.equal(fileTabKey({ upload: 2 }, [7, 6]), null);
  assert.equal(fileTabKey({ reading: "unreviewed", undated: true }, []), null);
  assert.deepEqual(fileTabPatch("upload:7"), { reading: "", undated: "", upload: "7" });
  assert.deepEqual(fileTabPatch("undated"), { reading: "", undated: "1", upload: "" });
  assert.deepEqual(fileTabPatch(ALL_FILES), { reading: "", undated: "", upload: "" });
});

test("an upload is named by its day, with the time when two share it and the year when not this year", () => {
  const now = new Date("2026-12-20T12:00:00");
  const a = up(1, "2026-12-01T09:05:00"), b = up(2, "2026-12-01T14:30:00"), c = up(3, "2025-11-03T10:00:00", "email");
  assert.equal(uploadName(a, [a], now), "Upload 1 Dec");
  assert.equal(uploadName(b, [a, b], now), "Upload 1 Dec, 14:30");
  assert.equal(uploadName(c, [a, b, c], now), "Email import 3 Nov 2025");
});

test("removing the privilege pill shows all evidence; removing that goes back to the default", () => {
  assert.equal(privilegeAfter("court", ["privileged"]), "privileged");
  assert.equal(privilegeAfter("court", []), "all");
  assert.equal(privilegeAfter("all", []), "court");
  assert.equal(privilegeAfter("privileged", []), "court");
  assert.equal(privilegeAfter("court", ["secret"]), "all");
});

test("list results and upload counts follow the tab filters", () => {
  const base = { related: null, filter: "", flagFilter: "", kind: "", processing: "", linked: false };
  const result = evidenceResults(rows, { ...base, view: { reading: "unreviewed" }, progress });
  assert.deepEqual(result.rows.map((r) => r.label), ["EV-3", "EV-4", "EV-5"]);
  assert.equal(result.uploadCount(2), 1);
  assert.equal(result.uploadCount(1), 0);
});

test("a saved view keeps its tab and counts it", () => {
  const params = new URLSearchParams("reading=part_read&undated=1&upload=1");
  const definition = viewDefinition("court", params);
  assert.deepEqual(definition, { side: "court", reading: "part_read", undated: true, upload: 1 });
  const saved: SavedView = { id: 4, name: "Started", definition, revision: 1, updated_at: "", unavailable: [] };
  const back = viewParams(saved);
  assert.equal(back.get("reading"), "part_read");
  assert.equal(back.get("undated"), "1");
  assert.equal(back.get("upload"), "1");
  assert.ok(sameDefinition(viewDefinition("court", back), definition));
  assert.equal(viewCount(rows, definition, undefined, progress), 1);
  assert.equal(viewCount(rows, { side: "all", reading: "unreviewed" }, undefined, progress), 3);
});

test("an upload with no files on this side is never a tab or a filter option", () => {
  const counted = [{ ...up(3, "2026-12-01T09:00:00Z"), count: 2 }, { ...up(2, "2026-11-01T09:00:00Z"), count: 0 }];
  assert.deepEqual(shownUploads(counted).map((u) => u.id), [3]);
  assert.deepEqual(shownUploads([]), []);
});

test("an own order is saved with the view, compared by its rows, and read from the view, not the URL", () => {
  const params = new URLSearchParams("view=all&sort=custom");
  const definition = viewDefinition("all", params, ["EV-2", "EV-1"]);
  assert.deepEqual(definition, { side: "all", sort: "custom", order: ["EV-2", "EV-1"] });
  assert.equal(sameDefinition(definition, { ...definition, order: ["EV-2", "EV-1"] }), true);
  assert.equal(sameDefinition(definition, { ...definition, order: ["EV-1", "EV-2"] }), false);
  assert.deepEqual(viewDefinition("all", params), { side: "all" }); // nothing placed yet
  const view: SavedView = { id: 4, name: "Mine", definition, revision: 1, updated_at: "", unavailable: [] };
  assert.equal(viewParams(view).toString(), "view=all&sort=custom&saved=4");
});
