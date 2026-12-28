import assert from "node:assert/strict";
import { test } from "node:test";
import type { CourtDateItem } from "../calendar/api.ts";
import { repliesByDocument, replyBody, replyProblem, replyWords, sourceWords, startingDays, type DayWords } from "./replyDates.ts";
import type { ProceduralEventRow } from "./types.ts";

const lee = { id: 1, name: "Jordan Lee", side: "ours" };
const northgate = { id: 2, name: "Northgate", side: "opposing" };
const row = (over: Partial<CourtDateItem>) => ({
  id: 1, status: "scheduled", start_at: "2027-01-06", basis: "court", source_label: "", reply_to: { id: 7, label: "Notice" },
  reply_party: lee, ...over,
}) as CourtDateItem;
const at = (today: string): DayWords => ({ day: (r) => r.start_at, text: (r) => `<${r.start_at}>`, today });

test("an open date says who replies and by when", () => {
  assert.equal(replyWords(row({}), at("2027-01-01")).main, "You: reply by <2027-01-06>");
  assert.equal(replyWords(row({ reply_party: northgate }), at("2027-01-01")).main, "Northgate: reply by <2027-01-06>");
  assert.equal(replyWords(row({ reply_party: null }), at("2027-01-01")).main, "Reply by <2027-01-06>");
});

test("the day itself is not passed; the day after says so and nothing more", () => {
  assert.equal(replyWords(row({}), at("2027-01-06")).state, "open");
  const passed = replyWords(row({}), at("2027-01-07"));
  assert.deepEqual([passed.state, passed.main, passed.who], ["passed", "Reply date passed <2027-01-06>", "You"]);
  assert.doesNotMatch(JSON.stringify(passed), /late|overdue|default/i);
});

test("a given reply says so, with the day it was due", () => {
  const done = replyWords(row({ status: "completed" }), at("2027-02-01"));
  assert.deepEqual([done.state, done.main, done.who], ["done", "You: replied", "Reply was due <2027-01-06>"]);
  assert.equal(replyWords(row({ status: "completed", reply_party: null }), at("2027-02-01")).main, "Replied");
});

test("each source has its own words", () => {
  const words = (basis: CourtDateItem["basis"], source_label = "") => Object.values(sourceWords({ basis, source_label })).join(" ").trim();
  assert.equal(words("court"), "Set by the court");
  assert.equal(words("document"), "Written in a document");
  assert.equal(words("document", "COR-0061"), "Written in COR-0061");
  assert.equal(words("agreed", "COR-0061"), "Agreed, COR-0061");
  assert.equal(words("worked_out"), "Worked out by a person");
  assert.equal(words("worked_out", "COR-0061"), "Worked out from COR-0061");
  assert.equal(words(""), "Source not recorded");
});

test("a document lists its open dates first, soonest first, and leaves out cancelled ones and other deadlines", () => {
  const rows = [
    row({ id: 1, status: "completed" }), row({ id: 2, start_at: "2027-02-01" }), row({ id: 3, status: "tentative" }),
    row({ id: 4, status: "cancelled" }), row({ id: 5, status: "adjourned" }), row({ id: 6, reply_to: null }),
    row({ id: 8, status: "completed", start_at: "2027-01-20" }),
  ];
  const found = repliesByDocument(rows, (r) => r.start_at);
  assert.deepEqual([...found.keys()], [7]);
  assert.deepEqual(found.get(7)!.map((r) => r.id), [3, 2, 8, 1]);
});

const draft = { party: 1, due: "2027-01-06", basis: "worked_out", note: "Rule 8-1(9)", from: "2026-12-16", event: 9 } as const;

test("a date someone worked out needs its rule and its starting day", () => {
  assert.equal(replyProblem(draft), null);
  assert.match(replyProblem({ ...draft, note: " " })!, /rule/);
  assert.match(replyProblem({ ...draft, from: "" })!, /counted from/);
  assert.match(replyProblem({ ...draft, basis: "" })!, /where/);
  assert.match(replyProblem({ ...draft, due: "" })!, /reply date/);
  assert.equal(replyProblem({ ...draft, basis: "agreed", note: "", from: "" }), null);
});

test("only a worked-out date sends a starting day, and an unchanged day keeps its time", () => {
  assert.equal(replyBody(7, draft).counted_event, 9);
  const agreed = replyBody(7, { ...draft, basis: "agreed" });
  assert.deepEqual([agreed.counted_from, agreed.counted_event, agreed.start_at], [null, null, "2027-01-06T00:00"]);
  assert.ok(!("start_at" in replyBody(7, draft, "2027-01-06")));
  assert.equal(replyBody(7, draft, "2027-01-05").all_day, true);
});

test("service comes first, with each day a person was served", () => {
  const event = (id: number, event_kind: string, event_date: string | null, served: [string, string][] = []) => ({
    id, event_kind, event_kind_label: event_kind === "served" ? "Served" : "Filed", event_date,
    recipients: served.map(([recipient_name, served_on]) => ({ recipient_name, served_on })),
  }) as unknown as ProceduralEventRow;
  const days = startingDays([
    event(1, "filed", "2026-12-15"), event(2, "served", "2026-12-16", [["Jordan Lee", "2026-12-17"]]), event(3, "heard", "2026-12-18"),
    event(4, "filed", null),
  ], (d) => d);
  assert.deepEqual(days.map((d) => [d.event, d.label]), [
    [2, "Served on Jordan Lee, 2026-12-17"], [2, "Served, 2026-12-16"], [1, "Filed, 2026-12-15"],
  ]);
});
