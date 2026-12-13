// Run: node --test core/web/src/features/chats/transcripts/words.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { bigSizeWords, blockedWords, byMedia, jobWords, languageWords, timeWords, transcriptLabel, type ChatTranscripts, type Transcript, type TranscriptJob } from "./words.ts";

const transcript = (over: Partial<Transcript> = {}): Transcript => ({
  id: 1, media: 7, status: "candidate", status_label: "Not checked", language: "ko", language_set: false, text: "안녕하세요",
  machine_text: "안녕하세요", corrected: false, segments: [[0, 1.2, "안녕하세요"]], duration_s: 1.2, engine: "faster-whisper",
  model: "large-v3-turbo", model_sha256: "a".repeat(64), audio_sha256: "b".repeat(64), decided_by: null, decided_at: null, others: 0, ...over,
});
const job = (over: Partial<TranscriptJob> = {}): TranscriptJob => ({
  job_id: "j", status: "running", status_label: "Running", done: 3, total: 12, cancel_requested: false, model: "large-v3-turbo",
  include_video: false, language: "", problems: [], error: "", created_at: "", finished_at: null, ...over,
});

describe("transcript words", () => {
  it("labels a transcript with its model and state in words", () => {
    assert.equal(transcriptLabel(transcript()), "Transcript · large-v3-turbo · not checked");
    assert.equal(
      transcriptLabel(transcript({ status: "checked", status_label: "Checked", corrected: true })),
      "Transcript · large-v3-turbo · checked · corrected by hand",
    );
  });
  it("says how the language was arrived at", () => {
    assert.equal(languageWords(transcript()), "language ko (detected)");
    assert.equal(languageWords(transcript({ language: "en", language_set: true })), "language en (set by you)");
    assert.equal(languageWords(transcript({ language: "" })), "language not known");
  });
  it("writes a moment in the sound", () => {
    assert.equal(timeWords(0), "0:00");
    assert.equal(timeWords(75.4), "1:15");
    assert.equal(timeWords(3725), "1:02:05");
  });
});

describe("run words", () => {
  it("shows progress while running and the outcome afterwards", () => {
    assert.equal(jobWords(job()), "Running · 3 of 12 files · large-v3-turbo");
    assert.equal(jobWords(job({ cancel_requested: true })), "Stopping…");
    const done = job({ status: "done", status_label: "Done", done: 11, problems: [{ media: 1, name: "a.opus", reason: "x" }] });
    assert.equal(jobWords(done), "Last run: done, 11 of 12 files, 1 skipped");
    assert.equal(jobWords(job({ status: "cancelled", status_label: "Stopped", done: 1, total: 1 })), "Last run: stopped, 1 of 1 file");
  });
  it("says why transcribing is not possible", () => {
    const base = { engine: { name: "faster-whisper", available: true }, model: "small" };
    assert.equal(blockedWords(base), null);
    assert.match(blockedWords({ ...base, model: null }) ?? "", /No speech model/);
    assert.match(blockedWords({ ...base, engine: { name: "faster-whisper", available: false } }) ?? "", /not installed/);
  });
  it("finds a file's transcript and writes model sizes", () => {
    const data = { transcripts: [transcript({ media: 9 })] } as ChatTranscripts;
    assert.equal(byMedia(data).get(9)?.id, 1);
    assert.equal(byMedia(undefined).size, 0);
    assert.equal(bigSizeWords(486_000_000), "486 MB");
    assert.equal(bigSizeWords(1_620_000_000), "1.6 GB");
  });
});
