import assert from "node:assert/strict";
import { test } from "node:test";
import { translatedByWords, translationsFor, translationView, type DocumentTranslation } from "./documentTranslations.ts";

const row = (id: number, page: number | null, more: Partial<DocumentTranslation> = {}): DocumentTranslation => ({
  id, page, language: "ko", text: "t", edited: false, provider_name: "Agent", model_id: "model-x",
  accepted_by: "owner", accepted_at: null, ...more,
});

test("a page shows its own translation, then the whole document's, and names the other translated pages", () => {
  const rows = [row(1, null), row(2, 7), row(3, 2), row(4, 2, { language: "fr" }), row(5, 7, { language: "fr" })];
  const at2 = translationsFor(rows, 2);
  assert.deepEqual(at2.here.map((t) => t.id), [3, 4, 1]);
  assert.deepEqual(at2.pages, [7]);
  assert.deepEqual(translationsFor(rows, 9).pages, [2, 7]);
});

test("who made it and who accepted it", () => {
  assert.equal(translatedByWords(row(1, 1)), "model-x · accepted by owner");
  assert.equal(translatedByWords(row(1, 1, { edited: true, model_id: "" })),
    "Agent, wording changed by a person · accepted by owner");
});

test("a suggestion names the document, page and language, even when the text is not on this copy", () => {
  const v = translationView({ label: "EV-0001", document: "Letter", version: 1, page: 2, language: "ko", text: "글" });
  assert.deepEqual([v.label, v.page, v.name, v.text], ["EV-0001", 2, "Korean, page 2", "글"]);
  const gone = translationView({ page: null, language: "fr-CA" });
  assert.deepEqual([gone.label, gone.name, gone.text], ["", "French, whole document", ""]);
  assert.equal(translationView({}).name, "");
});
