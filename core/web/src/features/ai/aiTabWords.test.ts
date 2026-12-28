import assert from "node:assert/strict";
import { test } from "node:test";
import { activityRows, activitySummary, citationHref, citationLabel, inFlight, privacyNote, QUESTION_WORDS, readerSelection, RUN_WORDS, scopeWords, selectionTitle, summariseQuestion } from "./aiTabWords.ts";

test("every question state has plain words, and only queued or running are in flight", () => {
  assert.equal(Object.keys(QUESTION_WORDS).length, 7);
  assert.ok(inFlight("queued") && inFlight("running"));
  assert.ok(!inFlight("ok") && !inFlight("provider_error") && !inFlight(undefined));
});

test("the privacy note says where a question goes", () => {
  assert.equal(privacyNote({ name: "Ollama", destination: "local_ai" }), "Local AI (Ollama): stays on this computer");
  assert.match(privacyNote({ name: "OpenAI", destination: "hosted_ai" }), /^Sent to OpenAI: privileged/);
  assert.equal(privacyNote(null), "");
});

test("a citation opens the reader at its page and anchor", () => {
  const c = { anchor_id: 7, label: "EV-0042", version: 2, page: 3, quote: "…" };
  assert.equal(citationHref("C 1", c), "/c/C%201/read/EV-0042?v=2&page=3&anchor=7&ai=1");
  assert.equal(citationLabel(c), "EV-0042 v2 p. 3");
  assert.equal(citationHref("C1", { ...c, anchor_id: null, page: 0 }), "/c/C1/read/EV-0042?v=2");
});

const NOW = Date.parse("2026-12-16T12:00:00Z");
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString();
const q = (id: number, status: string, finishedMin: number | null) => ({
  id, question: `Q${id}`, status: status as never, profile_name: "Ollama", created_at: ago(30),
  finished_at: finishedMin === null ? null : ago(finishedMin),
});
const run = (id: string, status: string, finishedMin: number | null) => ({
  run_id: id, prompt: `P${id}`, status: status as never, agent_id: "claude", created_at: ago(20),
  finished_at: finishedMin === null ? null : ago(finishedMin),
});

test("activity lists running jobs first, then the recently finished; old ones drop off", () => {
  const rows = activityRows(
    [q(1, "ok", 2), q(2, "queued", null), q(3, "ok", 60), q(4, "provider_error", 5)],
    [run("r1", "running", null), run("r2", "completed", 1)],
    NOW,
  );
  // Running first (the newer start first), then finished, newest first; question 3 finished an hour ago.
  assert.deepEqual(rows.map((r) => r.key), ["run:r1", "question:2", "run:r2", "question:1", "question:4"]);
  assert.deepEqual([rows[0].state, rows[1].state], ["Working…", "Waiting to start"]);
  assert.equal(RUN_WORDS.refused, "Not allowed to run here");
});

test("only a waiting question or a live run can be stopped; failed or stopped questions can be asked again", () => {
  const [waiting] = activityRows([q(1, "queued", null)], [], NOW);
  const [running] = activityRows([q(2, "running", null)], [], NOW);
  const [failed] = activityRows([q(3, "auth_error", 1)], [], NOW);
  const [stopped] = activityRows([q(4, "cancelled", 1)], [], NOW);
  const [liveRun] = activityRows([], [run("r", "queued", null)], NOW);
  assert.deepEqual([waiting.canStop, running.canStop, liveRun.canStop], [true, false, true]);
  assert.deepEqual([failed.canRetry, stopped.canRetry, waiting.canRetry], [true, true, false]);
});

test("the top bar's words: working, then needs a look, then finished", () => {
  assert.equal(activitySummary(activityRows([q(1, "running", null), q(2, "auth_error", 1)], [], NOW)), "AI working · 1");
  assert.equal(activitySummary(activityRows([q(2, "auth_error", 1), q(3, "ok", 1)], [], NOW)), "AI needs a look · 1");
  assert.equal(activitySummary(activityRows([q(3, "ok", 1)], [run("r", "completed", 3)], NOW)), "AI finished · 2");
});

test("an answer about a selection names it briefly", () => {
  assert.equal(scopeWords([]), "About the whole case");
  assert.equal(scopeWords(["EV-0003"]), "About EV-0003");
  assert.equal(scopeWords(["EV-0003", "EV-0007"]), "About EV-0003 and EV-0007");
  assert.equal(scopeWords(["EV-0003", "EV-0007", "EV-0009"]), "About EV-0003 and 2 more");
  assert.equal(selectionTitle(["EV-0003"]), "EV-0003");
  assert.equal(selectionTitle(["EV-0003", "EV-0007"], "file"), "2 selected files");
});

test("Summarise asks a plain question about the selection", () => {
  const q = summariseQuestion();
  assert.ok(q.startsWith("Summarise the selected material. "));
  assert.match(q, /key dates/);
  assert.match(q, /quote the passages/);
});

test("preset jobs share activity ordering and expiry with questions", () => {
  const job = {
    key: "job:1", kind: "job" as const, id: "1", title: "Find deadlines", state: "Reading", who: "Local",
    running: true, failed: false, canStop: false, canRetry: false, at: ago(25),
  };
  const rows = activityRows([q(1, "ok", 1)], [], NOW, undefined, [job, { ...job, key: "old", running: false }]);
  assert.deepEqual(rows.map((r) => r.key), ["job:1", "question:1"]);
  assert.equal(activitySummary(rows), "AI working · 1");
});

test("reader Ask uses the visible current label only for the latest document", () => {
  const detail = { label: "EV-0043", versions: [{ number: 1 }, { number: 2 }] };
  for (const search of ["", "v=2&page=1"]) {
    assert.deepEqual(readerSelection(detail, new URLSearchParams(search))?.labels, ["EV-0043"]);
  }
  for (const search of ["v=1", "v=3", "reading=9", "from=C2", "v=bad"]) {
    assert.equal(readerSelection(detail, new URLSearchParams(search)), null);
  }
  assert.equal(readerSelection(undefined, new URLSearchParams()), null);
});
