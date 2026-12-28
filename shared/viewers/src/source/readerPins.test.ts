import assert from "node:assert/strict";
import test from "node:test";
import { opensText, readerPin, sectionMatch } from "./readerPins.ts";

test("a cited reading follows the anchor across reprocessing", () => {
  for (const kind of ["docx", "email", "html", "markdown", "rtf", "odt", "xlsx", "ods", "csv", "other"]) {
    assert.deepEqual(readerPin(kind, 91, 18), { anchor: 91 });
    assert.equal(readerPin(kind), undefined);
  }
  assert.deepEqual(readerPin("docx", 91, 18, 47), { reading: 47 });
  assert.deepEqual(readerPin("ods", undefined, 18), { row: 18 });
  assert.equal(readerPin("docx", undefined, 18), undefined);
  assert.equal(readerPin("pdf", 91), undefined);
});

test("a fixed copy only replaces the cited section when the user asks for it", () => {
  const section = { id: 12, locator: { kind: "section" as const, block_key: "p1", block_keys: ["p1"],
    block_type: "paragraph", heading_path: [], lines: null, page_hint: null } };
  for (const type of ["docx", "email"]) {
    assert.equal(opensText(type, section), true);
    assert.equal(opensText(type, section, 12), false);
    assert.equal(opensText(type, { ...section, id: 13 }, 12), true);
    assert.equal(opensText(type, { id: 11, locator: {
      kind: "pdf_page", copy: "fixed", page: 2, page_end: 2, rendition: 45,
    } }), false);
    assert.equal(opensText(type), false);
  }
});

test("a search result points at code points in one current section and never pins a different reading", () => {
  const model = { kind: "docx", run: { id: 23 }, blocks: [{ id: 92, text: "🏝 청구", page_hint: 3 }] };
  const hit = sectionMatch(model, "23.92.2.4");
  assert.deepEqual(hit?.segments, [{ block_id: 92, start: 2, end: 4 }]);
  assert.equal(hit?.locator.page_hint, 3);
  assert.equal(opensText("docx", hit), true);
  assert.equal(opensText("docx", hit, hit?.id), false);
  for (const bad of ["23.92.0.5", "23.92.2.2", "23.92.3.1", "23.92.-1.2", "23.92.0.2.1", "23.94.0.2", "22.92.0.1", "1e5.92.0.1"]) {
    assert.equal(sectionMatch(model, bad), undefined);
  }
  assert.equal(sectionMatch({ ...model, historical: true }, hit?.id), undefined);
  assert.equal(sectionMatch({ ...model, kind: "xlsx" }, hit?.id), undefined);
  assert.ok(sectionMatch({ ...model, kind: "other", reader_kind: "odt" }, hit?.id));
});
