import assert from "node:assert/strict";
import test from "node:test";
import { inboxKindUrl, jobRunLine, latestJobRun, readNote, suggestionActivity } from "./proposalJobWords.ts";

test("the newest run of a job for its target, and its line", () => {
  const runs = [
    { status: "running", created_count: 0, scope: { kind: "proof_check", id: "A2" } },
    { status: "done", created_count: 2, scope: { kind: "proof_check", id: "A1" } },
    { status: "done", created_count: 0, scope: { kind: "proof_check", id: "A1" } },
    { status: "done", created_count: 5, scope: { kind: "claim", id: "A1" } },
  ];
  assert.equal(latestJobRun(runs, "proof_check", "A1"), runs[1]);
  assert.equal(latestJobRun(runs, "deadlines", "A1"), undefined);
  assert.equal(jobRunLine(runs[1], ["concern", "concerns"]), "Finished: 2 concerns to review");
  assert.equal(jobRunLine(runs[2], ["concern", "concerns"]), "Finished: no new concerns found");
  assert.equal(jobRunLine(runs[0], ["concern", "concerns"], "Checking…"), "Checking…");
  assert.equal(jobRunLine({ ...runs[0], status: "failed", error: "No AI." }, ["x", "xs"]), "Failed: No AI.");
});

test("the Inbox link narrows to the kind", () => {
  assert.equal(inboxKindUrl("C1", "Weak proof to look at"), "/c/C1/suggestions?from=proposal&kind=Weak+proof+to+look+at");
});

test("a run that could not read everything says so", () => {
  const run = { status: "done", created_count: 1, scope: { kind: "deadlines", id: "newest", partly_read: 1, not_read: 3 } };
  assert.equal(
    jobRunLine(run, ["deadline", "deadlines"]),
    "Finished: 1 deadline to review. Too much text: 1 item was only partly read and 3 items were not read.",
  );
  assert.equal(readNote({ kind: "deadlines", id: "x", partly_read: 0, not_read: 0 }), "");
  assert.equal(readNote({ kind: "deadlines", id: "x" }), "");
  assert.match(readNote({ kind: "draft_edits", id: "x", partial: true }), /beginning/);
  assert.match(readNote({ kind: "proof_check", id: "x", partial: true, limited: true }), /part.*more suggestions/);
});

test("activity opens the matching queue only for jobs with suggestions", () => {
  const run = { run_id: "r", status: "queued", created_count: 0, scope: { kind: "deadlines", id: "newest" },
    profile: { name: "Test" }, created_at: "2026-12-01", finished_at: null };
  assert.equal(suggestionActivity("C1", run).href, undefined);
  assert.equal(suggestionActivity("C1", run).running, true);
  for (const kind of ["deadlines", "proof_check", "draft_edits", "incident", "claim", "event", "document_facts"]) {
    const row = suggestionActivity("C1", { ...run, scope: { kind, id: "1" }, status: "done", created_count: 1 });
    assert.equal(row.running, false);
    assert.match(row.href ?? "", /C1\/suggestions\?from=/);
  }
});

test("a partially verified deadline list warns about discarded dates", () => {
  const run = { status: "done", created_count: 2, scope: { kind: "deadlines", id: "newest", unverified: 1 } };
  assert.match(jobRunLine(run, ["deadline", "deadlines"]), /2 deadlines to review.*Could not verify 1 suggested date\./);
  assert.match(readNote({ ...run.scope, unverified: 2, not_read: 1 }), /not read.*verify 2 suggested dates/);
});

test("deadline checks report the sentence limit alongside unread items", () => {
  const note = readNote({ kind: "deadlines", id: "newest", partial: true, not_read: 2 });
  assert.match(note, /2 items were not read.*first 99 sentences/);
});

test("proof checks identify discarded concerns without a deadline warning", () => {
  const note = readNote({ kind: "proof_check", id: "A1", unverified: 1 });
  assert.match(note, /verify 1 proof concern against the linked evidence/);
  assert.doesNotMatch(note, /date|correspondence/);
});

test("reading an order names no order and says what was left out", () => {
  const run = { run_id: "r", status: "done", created_count: 2, scope: { kind: "order_terms", id: 41, unverified: 1, partial: true },
    profile: null, created_at: "2026-12-25", finished_at: null };
  const row = suggestionActivity("C1", run);
  assert.equal(row.title, "Find in the order");
  assert.match(row.state, /2 suggestions to review.*first 200 paragraphs.*1 answer could not be matched/);
  assert.match(row.href ?? "", /kind=Something\+a\+document\+requires/);
});

test("a run that left text out never reads as a complete one", () => {
  const run = { status: "done", created_count: 0, scope: { kind: "proof_check", id: "A1", some_left_out: true } };
  assert.equal(jobRunLine(run, ["concern", "concerns"]),
    "Finished: no new concerns found. Not complete: text addressed to an AI was left out.");
});


test("a repeated deadline scan reports existing dates alongside rejected ones", () => {
  const scope = { kind: "deadlines", id: "COR-2", unverified: 1, already_recorded: true };
  const line = jobRunLine({ status: "done", created_count: 0, scope }, ["date", "dates"]);
  assert.match(line, /no new dates found.*already in review or on the calendar.*verify 1 suggested date/);
  assert.doesNotMatch(readNote({ ...scope, kind: "proof_check" }), /on the calendar/);
});
