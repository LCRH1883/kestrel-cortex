import assert from "node:assert/strict";
import { test } from "node:test";
import type { EditionDetail, EntryRow, Preflight, ProductionRow } from "./types.ts";
import { deliveryLine, deliveryProblem, editionMeta, entryStatus, freezeWords, itemStatusLines, leakWords,
  markAsEvidencePath, moreMenu, problemFixes, productionAddSelection, redactionCandidates, sentWords, toolbarControls } from "./words.ts";

const entry = (over: Partial<EntryRow> = {}): EntryRow => ({
  id: 1, order: 1, label: "EV-0001", title: "Letter", available: true, version: 1, format: "pdf",
  format_label: "PDF", production_number: null, page_count: null, ...over,
});

const edition = (over: Partial<EditionDetail> = {}): EditionDetail => ({
  id: 10, production_id: 5, number: 1, status: "draft", status_label: "Draft", frozen: false, frozen_at: null,
  frozen_by: null, format_default: "pdf", manifest_sha256: "", entry_count: 1, created_at: "2026-12-20",
  sent_on: null, entries: [entry()], withdrawn: [], deliveries: [], ...over,
});

const preflight = (over: Partial<Preflight> = {}): Preflight => ({
  edition: 1, frozen: false, blockers: [], warnings: [], can_freeze: true, ...over,
});

test("an entry's status is said in words for every state", () => {
  assert.deepEqual(entryStatus(entry(), edition()), { state: "unchecked", text: "Not checked yet" });
  assert.deepEqual(entryStatus(entry(), edition(), preflight()), { state: "ready", text: "Ready" });
  assert.equal(entryStatus(entry({ production_number: "P-0003" }), edition(), preflight()).text, "Ready");
  const blocked = preflight({
    can_freeze: false,
    blockers: [
      { code: "not_shareable", entry_id: 1, label: "EV-0001", message: "x" },
      { code: "pdf_missing", entry_id: 1, label: "EV-0001", message: "y" },
      { code: "trashed", entry_id: 2, label: "EV-0002", message: "z" },
    ],
  });
  assert.deepEqual(entryStatus(entry(), edition(), blocked), { state: "blocked", text: "2 problems" });
  assert.deepEqual(entryStatus(entry({ id: 2 }), edition(), blocked), { state: "blocked", text: "1 problem" });
  const warned = preflight({ warnings: [{ code: "ocr_pages", entry_id: 1, label: "EV-0001", message: "w" }] });
  assert.deepEqual(entryStatus(entry(), edition(), warned), { state: "warning", text: "Check by eye" });
  assert.equal(entryStatus(entry({ production_number: "P-0002" }), edition(), warned).text, "Check by eye");
  assert.deepEqual(entryStatus(entry({ available: false }), edition(), preflight()),
    { state: "unavailable", text: "Not available" });
  assert.deepEqual(entryStatus(entry({ production_number: "P-0001" }), edition({ frozen: true }), undefined),
    { state: "produced", text: "Produced" });
});

test("a problem offers its fixes in plain words", () => {
  assert.deepEqual(problemFixes({ code: "pdf_missing", entry_id: 1, label: "EV-1", message: "", actions: ["make_pdf", "use_original"] })
    .map((f) => f.label), ["Make PDF", "Use original"]);
  assert.deepEqual(problemFixes({ code: "pdf_pending", entry_id: 1, label: "EV-1", message: "", actions: ["use_original"] })
    .map((f) => f.key), ["use_original"]);
  assert.deepEqual(problemFixes({ code: "not_evidence", entry_id: 1, label: "COR-1", message: "" }).map((f) => f.label),
    ["Mark as evidence first"]);
  assert.deepEqual(problemFixes({ code: "restricted", entry_id: 1, label: "EV-1", message: "" }), []);
  assert.equal(markAsEvidencePath("C 1", "COR-0004"), "/c/C%201/correspondence/COR-0004");
  assert.equal(markAsEvidencePath("C1", "CD-0002"), "/c/C1/documents");
});

test("the toolbar says why a control can't be used", () => {
  const none = toolbarControls(undefined, undefined);
  assert.ok(none.add.disabled && none.check.disabled && none.freeze.disabled && none.export.disabled);
  const draft = toolbarControls(edition(), preflight());
  assert.deepEqual([draft.add.disabled, draft.check.disabled, draft.freeze.disabled, draft.export.disabled],
    [false, false, false, true]);
  assert.match(draft.export.reason ?? "", /Freeze the edition first/);
  const blocked = toolbarControls(edition(), preflight({ can_freeze: false, blockers: [{ code: "x", entry_id: 1, label: null, message: "" }] }));
  assert.equal(blocked.freeze.reason, "Fix the 1 problem first.");
  const empty = toolbarControls(edition({ entries: [], entry_count: 0 }), undefined);
  assert.equal(empty.check.reason, "Add documents first.");
  const frozen = toolbarControls(edition({ frozen: true, status: "frozen" }), undefined);
  assert.ok(frozen.add.disabled && frozen.check.disabled && frozen.freeze.disabled);
  assert.equal(frozen.export.disabled, false);
  assert.match(frozen.add.reason ?? "", /never changes/);
});

test("the ⋯ menu offers New edition, Private log and Record that I sent this (frozen editions only)", () => {
  const ed1 = edition({ frozen: true, status: "frozen" });
  const prod = (editions: EditionDetail[]): ProductionRow => ({ id: 5, title: "First", recipient: "", created_at: "", editions });
  const frozenMenu = moreMenu(prod([ed1]), ed1);
  assert.deepEqual(frozenMenu.map((m) => [m.key, m.disabled]),
    [["new_edition", false], ["private_log", false], ["record_sent", false]]);
  assert.equal(frozenMenu[2].reason, undefined);
  const draftMenu = moreMenu(prod([ed1, edition({ id: 11, number: 2 })]), edition({ id: 11, number: 2 }));
  assert.equal(draftMenu[0].disabled, true);
  assert.match(draftMenu[0].reason ?? "", /Edition 2 is still a draft/);
  assert.equal(draftMenu[1].disabled, true);
  assert.equal(draftMenu[2].disabled, true);
  assert.match(draftMenu[2].reason ?? "", /Freeze the edition first/);
  assert.equal(moreMenu(prod([]), undefined)[0].reason, "Freeze the first edition before starting another.");
  assert.ok(moreMenu(undefined, undefined).every((m) => m.disabled));
});

test("freezing and a refused export are explained in plain words", () => {
  const w = freezeWords({ title: "First" }, edition({ entries: [entry(), entry({ id: 2 })] }));
  assert.equal(w.title, "Freeze edition 1 of “First”?");
  assert.ok(w.body.some((line) => line.includes("never changes")));
  assert.equal(w.body[0], "The 2 documents get their production numbers (P-…) now.");
  assert.equal(freezeWords({ title: "F" }, edition()).body[0], "The document gets its production number (P-…) now.");
  const leak = leakWords([{ file: "index.csv", kind: "evidence label", message: "index.csv would contain private information (evidence label: EV-0001)." }]);
  assert.match(leak.heading, /1 thing/);
  assert.deepEqual(leak.lines, ["index.csv would contain private information (evidence label: EV-0001)."]);
});

test("the inspector lists the derived status and the versions to confirm as redacted", () => {
  const one = { label: "EV-1", versions: [{ version: 1, statuses: [{ code: "not_produced", text: "Not produced." }] }] };
  assert.deepEqual(itemStatusLines(one), ["Not produced."]);
  const two = {
    label: "EV-1", needs_redaction: true,
    versions: [
      { version: 1, redaction_confirmed: false, statuses: [{ code: "not_produced", text: "Not produced." }] },
      { version: 2, redaction_confirmed: true, statuses: [{ code: "produced", text: "Produced as P-0001 in “First”, edition 1." }] },
    ],
  };
  assert.deepEqual(itemStatusLines(two), ["Version 1: Not produced.", "Version 2: Produced as P-0001 in “First”, edition 1."]);
  assert.deepEqual(redactionCandidates(two), [1]);
  assert.deepEqual(redactionCandidates({ ...two, needs_redaction: false }), []);
  assert.deepEqual(redactionCandidates({ ...two, needs_redaction: false, versions: [
    ...two.versions, { version: 3, statuses: [], generated_redaction: true },
  ] }), [3]);
  assert.equal(editionMeta(edition({ entry_count: 1 })), "Draft · 1 document");
  assert.equal(editionMeta(edition({ frozen: true, entry_count: 3 })), "Frozen, not sent yet · 3 documents");
  assert.equal(editionMeta(edition({ frozen: true, entry_count: 3, sent_on: "2026-12-20" })), "Sent 20 Dec 2026 · 3 documents");
});

test("a frozen edition says whether it was sent, and the send form says what is missing", () => {
  assert.equal(sentWords(edition({ frozen: true })), "Not recorded as sent");
  assert.equal(sentWords(edition({ frozen: true, sent_on: "2026-12-20" })), "Sent on 20 Dec 2026");
  assert.equal(sentWords(edition()), "");
  assert.equal(deliveryLine({ delivered_on: "2026-12-20", method_label: "Email", recipient: "Counsel" }), "20 Dec 2026 · Email · to Counsel");
  const ok = { delivered_on: "2026-12-19", method: "email", recipient: "Counsel" };
  assert.equal(deliveryProblem(ok, "2026-12-18", "2026-12-20"), "");
  assert.equal(deliveryProblem({ ...ok, delivered_on: "" }, null, "2026-12-20"), "Enter the date you sent it.");
  assert.equal(deliveryProblem({ ...ok, delivered_on: "2026-12-21" }, null, "2026-12-20"), "The date sent can't be in the future.");
  assert.match(deliveryProblem({ ...ok, delivered_on: "2026-12-17" }, "2026-12-18", "2026-12-20"), /before the edition was frozen \(18 Dec 2026\)/);
  assert.equal(deliveryProblem({ ...ok, recipient: " " }, null, "2026-12-20"), "Say who you sent it to.");
});

test("an add link pins an exact version only for a single evidence item", () => {
  assert.deepEqual(productionAddSelection(new URLSearchParams("add=EV-0001&add-version=2")),
    { labels: ["EV-0001"], version: { label: "EV-0001", number: 2 } });
  assert.deepEqual(productionAddSelection(new URLSearchParams("add=EV-0001,EV-0002&add-version=2")),
    { labels: ["EV-0001", "EV-0002"], version: undefined });
  assert.deepEqual(productionAddSelection(new URLSearchParams("add=EV-0001&add-version=1.5")),
    { labels: ["EV-0001"], version: undefined });
});
