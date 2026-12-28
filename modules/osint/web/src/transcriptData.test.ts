import assert from "node:assert/strict";
import test from "node:test";
import { languageLabel, preciseTime, transcriptQuery } from "./transcriptData.ts";

test("a selected range keeps its exact time through minute and hour boundaries", () => {
  assert.deepEqual([0, 8, 70, 100, 4580, 59999, 60000, 3723160, 172800000].map(preciseTime),
    ["0:00.0", "0:00.008", "0:00.07", "0:00.1", "0:04.58", "0:59.999", "1:00.0", "1:02:03.16", "48:00:00.0"]);
});

test("a spoken-text search is literal and keeps the chosen reading", () => {
  const params = new URLSearchParams(transcriptQuery({ reading: 4, page: 2, q: "부산 & 5%+" }));
  assert.deepEqual(Object.fromEntries(params), { reading: "4", page: "2", q: "부산 & 5%+" });
  assert.equal(transcriptQuery({ line: 7 }), "?line=7");
  assert.equal(transcriptQuery({ q: "" }), "");
  assert.equal(languageLabel("ko"), "Korean");
});
