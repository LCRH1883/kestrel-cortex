// Run: node --test shared/viewers/src/source/mediaWords.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { clock, mediaSpan, rangeLabel, spokenLines, timedWords, wordAt, wordsIn, type StoredSegment } from "./mediaWords.ts";

const SEGMENTS: StoredSegment[] = [
  [0, 2, "The meeting starts", [[0, 0.6, "The"], [0.6, 1.3, "meeting"], [1.3, 2, "starts"]]],
  [6, 9, "no word timings", []],
];

describe("media words", () => {
  it("keeps timed words and shares out a segment's time by word length", () => {
    const words = timedWords(SEGMENTS);
    assert.deepEqual(words.map((w) => w.text), ["The", "meeting", "starts", "no", "word", "timings"]);
    assert.deepEqual([words[1].start, words[1].end, words[1].segment], [0.6, 1.3, 0]);
    // "no word timings" = 2 + 4 + 7 letters over 3 seconds
    assert.equal(words[3].start, 6);
    assert.ok(Math.abs(words[4].start - (6 + (3 * 2) / 13)) < 1e-9);
    assert.ok(Math.abs(words[5].end - 9) < 1e-9);
  });

  it("groups words into spoken lines", () => {
    assert.deepEqual(spokenLines(timedWords(SEGMENTS)).map((l) => [l.start, Math.round(l.end), l.from, l.to]), [[0, 2, 0, 3], [6, 9, 3, 6]]);
    assert.deepEqual(spokenLines([]), []);
  });

  it("finds the word being spoken", () => {
    const words = timedWords(SEGMENTS);
    assert.equal(wordAt(words, 0), 0);
    assert.equal(wordAt(words, 0.7), 1);
    assert.equal(wordAt(words, 3), -1); // between segments
    assert.equal(wordAt(words, 8.9), 5);
    assert.equal(wordAt(words, 9.5), -1);
    assert.equal(wordAt([], 1), -1);
  });

  it("labels times like the server", () => {
    assert.equal(clock(6), "0:06.0");
    assert.equal(clock(14.46), "0:14.5");
    assert.equal(clock(3723), "1:02:03.0");
    assert.equal(rangeLabel(6, 14.5), "0:06.0–0:14.5");
  });

  it("reads the words in a range and a media anchor's span", () => {
    const words = timedWords(SEGMENTS);
    assert.equal(wordsIn(words, 0.5, 1.5), "The meeting starts");
    assert.deepEqual(mediaSpan({ kind: "media", start_s: 6, end_s: 14.5 }), [6, 14.5]);
    assert.equal(mediaSpan({ kind: "pdf_page", page: 1 }), null);
    assert.equal(mediaSpan(undefined), null);
  });
});

it("corrections are shown over the words that were heard, which are kept", () => {
  const segments: StoredSegment[] = [
    [0, 2, "The meeting starts", []],
    [6, 8, "the heron", [[6, 7, "the"], [7, 8, "heron"]]],
  ];
  const words = timedWords(segments, { "0:2": "started", "1:1": "Heron's" });
  assert.deepEqual(words.map((w) => w.text), ["The", "meeting", "started", "the", "Heron's"]);
  assert.deepEqual(words.map((w) => w.word), [0, 1, 2, 0, 1]);
  assert.equal(words[2].heard, "starts");
  assert.equal(words[1].heard, undefined);
  assert.equal(words[4].start, 7);
});
