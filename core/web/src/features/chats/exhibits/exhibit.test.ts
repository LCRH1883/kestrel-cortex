import assert from "node:assert/strict";
import { test } from "node:test";
import { exhibitBody, refusals, targetWords, transcriptTranslationsOpen, type ExhibitTarget } from "./exhibit.ts";

const a = { label: "EV-0001", version: 1, title: "Ana" };
const b = { label: "EV-0002", version: 2, title: "" };
const excerpt: ExhibitTarget = { kind: "excerpt", id: 7, title: "Budget morning", chats: [a, b] };
const run: ExhibitTarget = { kind: "run", chat: a, generation: 3, from: 4, to: 9 };

test("an excerpt is asked for by id, with only the chosen layers", () => {
  assert.deepEqual(exhibitBody(excerpt, false, { "EV-0001": 5 }), { excerpt: 7, translations: false, layers: {} });
  assert.deepEqual(exhibitBody(excerpt, true, { "EV-0001": 5, "EV-0009": 8 }), {
    excerpt: 7,
    translations: true,
    layers: { "EV-0001": 5 },
  });
});

test("translations without a layer chosen print none", () => {
  assert.deepEqual(exhibitBody(excerpt, true, {}), { excerpt: 7, translations: false, layers: {} });
});

test("a run names its chat, version, reading and messages", () => {
  assert.deepEqual(exhibitBody(run, true, { "EV-0001": 5 }), {
    label: "EV-0001",
    version: 1,
    generation: 3,
    from_seq: 4,
    to_seq: 9,
    translations: true,
    layers: { "EV-0001": 5 },
  });
  const current = exhibitBody({ ...run, generation: null }, false, {});
  assert.equal("generation" in current, false);
});

test("words for what is printed", () => {
  assert.equal(targetWords(run), "messages 4–9 of EV-0001");
  assert.equal(targetWords({ ...run, to: 4 }), "message 4 of EV-0001");
  assert.equal(targetWords(excerpt), "the excerpt “Budget morning” (2 chats)");
  assert.equal(targetWords({ ...excerpt, title: "", chats: [a] }), "the excerpt (1 chat)");
});

test("refusal reasons are read from the error body only when they are there", () => {
  const body = { detail: "no", refused: [{ code: "message_marked", label: "EV-0001", detail: "EV-0001: message 4 marked", seqs: [4] }, null, { code: "x" }] };
  assert.deepEqual(refusals(body).map((r) => r.code), ["message_marked"]);
  assert.deepEqual(refusals({ detail: "No such chat" }), []);
  assert.deepEqual(refusals(undefined), []);
});

test("transcripts are asked for only when chosen", () => {
  assert.equal("transcripts" in exhibitBody(run, false, {}), false);
  assert.equal(exhibitBody(run, false, {}, true).transcripts, true);
});

test("translations of transcripts are open only with a layer and the transcripts, and asked for only then", () => {
  assert.equal(transcriptTranslationsOpen(run, true, { "EV-0001": 5 }, true), true);
  assert.equal(transcriptTranslationsOpen(run, false, { "EV-0001": 5 }, true), false);
  assert.equal(transcriptTranslationsOpen(run, true, { "EV-0001": 5 }, false), false);
  assert.equal(transcriptTranslationsOpen(run, true, { "EV-0009": 5 }, true), false);
  assert.equal(transcriptTranslationsOpen(excerpt, true, { "EV-0002": 8 }, true), true);
  assert.equal(exhibitBody(run, true, { "EV-0001": 5 }, true, true).transcript_translations, true);
  assert.equal("transcript_translations" in exhibitBody(run, true, { "EV-0001": 5 }, true), false);
  assert.equal("transcript_translations" in exhibitBody(run, true, { "EV-0001": 5 }, false, true), false);
  assert.equal("transcript_translations" in exhibitBody(run, false, { "EV-0001": 5 }, true, true), false);
  assert.equal("transcript_translations" in exhibitBody(run, true, {}, true, true), false);
});

test("a source opens its chat at the run, in the reading printed when the chat was read again", async () => {
  const { sourceTarget, sourceWords, spansOf } = await import("./exhibit.ts");
  const run = { generation: 1, current_generation: 1, from_seq: 2, to_seq: 5, span: "messages 2–5" };
  const s = { label: "EV-0001", version: 1, title: "Ana", ...run };
  assert.deepEqual(sourceTarget(s), { label: "EV-0001", v: 1, msg: 2 });
  assert.equal(sourceWords(s), "version 1 · Ana · messages 2–5");
  const old = { ...s, current_generation: 2 };
  assert.deepEqual(sourceTarget(old), { label: "EV-0001", v: 1, msg: 2, gen: 1 });
  assert.equal(sourceWords(old), "version 1 · Ana · messages 2–5 · reading 1 (the chat has been read again since)");
  const hidden = { label: null, span: "message 9" };
  assert.equal(sourceTarget(hidden), null);
  assert.equal(sourceWords(hidden), "A chat that is not in this case any more, message 9");
  assert.equal(spansOf({ made_from: [s, hidden, { ...s, span: "message 9" }] }, "EV-0001"), "messages 2–5, message 9");
});
