// Run: node --test core/web/src/features/chats/timeline/voiceNotes.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { shownTranslation, transcriptLines, withTranscriptLines, type TimelineTranscript } from "./voiceNotes.ts";

const translation = { id: 7, layer: 3, target_language: "en", text: "Hello, the heron landed", status: "candidate", status_label: "To review", method_label: "Local AI", note: "", stale: false };
const t = (over: Partial<TimelineTranscript> = {}): TimelineTranscript => ({
  id: 1,
  media: 5,
  name: "PTT-1.opus",
  text: "안녕하세요 the heron landed",
  language: "ko",
  language_set: false,
  model: "large-v3-turbo",
  status: "checked",
  status_label: "Checked",
  corrected: false,
  decided_by: "tester",
  translation,
  ...over,
});

describe("shownTranslation", () => {
  it("is the translation, unless there is none, it was rejected or it is empty", () => {
    assert.equal(shownTranslation(t()), translation);
    assert.equal(shownTranslation(t({ translation: null })), null);
    assert.equal(shownTranslation(t({ translation: { ...translation, status: "rejected" } })), null);
    assert.equal(shownTranslation(t({ translation: { ...translation, text: "" } })), null);
  });
});

describe("transcriptLines", () => {
  it("labels the transcript and its translation in words, as their own lines", () => {
    assert.deepEqual(transcriptLines([t()]), [
      "    [transcript of PTT-1.opus · large-v3-turbo · checked] 안녕하세요 the heron landed",
      "    [translation · Local AI · To review] Hello, the heron landed",
    ]);
  });
  it("says when the text was corrected by hand and when the translation is of an earlier text", () => {
    const lines = transcriptLines([t({ corrected: true, translation: { ...translation, stale: true } })]);
    assert.equal(lines[0], "    [transcript of PTT-1.opus · large-v3-turbo · checked · corrected by hand] 안녕하세요 the heron landed");
    assert.equal(lines[1], "    [translation · Local AI · To review · made from an earlier text of this transcript] Hello, the heron landed");
  });
  it("leaves out a rejected translation and anything that is not a checked transcript", () => {
    assert.equal(transcriptLines([t({ translation: { ...translation, status: "rejected" } })]).length, 1);
    assert.deepEqual(transcriptLines([t({ status: "candidate", status_label: "Not checked" }), t({ status: "rejected" }), t({ text: "" })]), []);
    assert.deepEqual(transcriptLines(undefined), []);
    assert.deepEqual(transcriptLines(null), []);
  });
  it("keeps later lines of a long text indented under its label", () => {
    assert.equal(transcriptLines([t({ text: "one\ntwo", translation: null })])[0], "    [transcript of PTT-1.opus · large-v3-turbo · checked] one\n    two");
  });
});

describe("withTranscriptLines", () => {
  it("puts the transcript lines after the message's own, and adds nothing without transcripts", () => {
    assert.equal(withTranscriptLines("12:08 Sam Lee: PTT-1.opus (file attached)", [t({ translation: null })]), "12:08 Sam Lee: PTT-1.opus (file attached)\n    [transcript of PTT-1.opus · large-v3-turbo · checked] 안녕하세요 the heron landed");
    assert.equal(withTranscriptLines("12:06 Alex Doe: Running late", []), "12:06 Alex Doe: Running late");
    assert.equal(withTranscriptLines("12:06 Alex Doe: Running late", undefined), "12:06 Alex Doe: Running late");
  });
});
