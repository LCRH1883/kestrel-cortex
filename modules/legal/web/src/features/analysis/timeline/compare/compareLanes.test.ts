import assert from "node:assert/strict";
import { test } from "node:test";
import {
  alignLanes, laneTitle, laneUrl, monthBuckets, monthRange, readLane, readLanes, writeLane,
} from "./compareLanes.ts";
import { comparedPeople, markCounts, marksByEvent, marksUrl, onlyPerson, rowDiffers, saidEvents, type LaneMark } from "./accountLanes.ts";

const ev = (id: number, date: string | null, description = `E${id}`) => ({
  id, description, date_start: date, date_label: date ?? "Undated",
});

test("the same event in several lanes sits on one row, counted once per lane", () => {
  const ours = [ev(1, "2025-03-03"), ev(2, "2025-03-04"), ev(3, "2025-03-06")];
  const theirs = [ev(2, "2025-03-04"), ev(4, "2025-03-09")];
  const docs = [ev(4, "2025-03-09"), ev(2, "2025-03-04"), ev(5, null)];
  const rows = alignLanes([ours, theirs, docs]);
  assert.deepEqual(rows.map((r) => r.id), [1, 2, 3, 4, 5]);
  const same = rows.find((r) => r.id === 2)!;
  assert.equal(same.lanes, 3);
  assert.deepEqual(same.cells.map((c) => c?.id ?? null), [2, 2, 2]);
  const four = rows.find((r) => r.id === 4)!;
  assert.deepEqual(four.cells.map((c) => c?.id ?? null), [null, 4, 4]);
  assert.equal(rows.find((r) => r.id === 1)!.lanes, 1);
  assert.equal(rows.at(-1)!.date_start, null, "undated rows come last");
});

test("rows are in date order with ties by id, and a window keeps dated events inside it", () => {
  const rows = alignLanes([[ev(9, "2025-02-01"), ev(3, "2025-01-15")], [ev(7, "2025-01-15")]]);
  assert.deepEqual(rows.map((r) => r.id), [3, 7, 9]);
  const windowed = alignLanes([[ev(1, "2025-02-28"), ev(2, "2025-03-01"), ev(3, null)], [ev(4, "2025-03-31")]],
    "2025-03-01", "2025-03-31");
  assert.deepEqual(windowed.map((r) => r.id), [2, 4]);
});

test("months are bucketed from first to last with empty months as 0", () => {
  const b = monthBuckets(["2024-12-30", "2025-01-02", "2025-03-01", "2025-03-31T10:00", null, "", "bad"]);
  assert.deepEqual(b, [
    { month: "2024-12", count: 1 }, { month: "2025-01", count: 1 }, { month: "2025-02", count: 0 },
    { month: "2025-03", count: 2 },
  ]);
  assert.deepEqual(monthBuckets([null]), []);
  assert.equal(monthBuckets(["2000-01-01", "2030-01-01"], 12).length, 12);
});

test("a dragged month range covers whole months in either direction", () => {
  assert.deepEqual(monthRange("2025-05", "2025-02"), { from: "2025-02-01", to: "2025-05-31" });
  assert.deepEqual(monthRange("2024-02", "2024-02"), { from: "2024-02-01", to: "2024-02-29" });
  assert.deepEqual(monthRange("2024-12", "2024-12"), { from: "2024-12-01", to: "2024-12-31" });
});

test("lanes round-trip through the URL and ask the chronology with their filters", () => {
  assert.deepEqual(readLane("claim=A1;party=3;kind=core;view=v7"), { claim: "A1", party: 3, kind: "core", view: "v7" });
  assert.deepEqual(readLane("party=x;kind=odd;junk"), {});
  assert.equal(writeLane({ claim: "A1", kind: "context" }), "claim=A1;kind=context");
  assert.equal(writeLane({}), "all");
  const params = new URLSearchParams("lane=claim%3DA1&lane=all&lane=kind%3Dcore&lane=x&lane=y");
  assert.equal(readLanes(params).length, 4);
  assert.equal(readLanes(new URLSearchParams()).length, 2);
  assert.equal(laneUrl("C 1", { claim: "A1", party: 2, kind: "core" }), "proceedings/C%201/chronology?claim=A1&party=2&kind=core");
  assert.equal(laneTitle({ claim: "A1", party: 2 }, () => "Patel"), "A1 · Patel");
  assert.equal(laneTitle({}), "All events");
});

test("a lane can be what one person said, and old addresses still open", () => {
  assert.deepEqual(readLane("claim=A1;account=4"), { claim: "A1", account: 4 });
  assert.deepEqual(readLane("account=0"), {});
  assert.equal(writeLane({ claim: "A1", party: 3, account: 4, kind: "core" }), "claim=A1;party=3;account=4;kind=core");
  assert.equal(laneUrl("C1", { account: 4 }), "proceedings/C1/chronology?party=4");
  assert.equal(laneUrl("C1", { account: 4, party: 3 }), "proceedings/C1/chronology?party=3");
  assert.equal(laneTitle({ account: 4 }, () => "Jordan Lee"), "What Jordan Lee said");
  const old = "claim=A1;party=3;kind=core;view=v7";
  assert.equal(writeLane(readLane(old)), old);
});

const by = (id: number, ...parties: number[]) => ({
  ...ev(id, "2024-03-12"), accounts: parties.map((p, i) => ({ id: id * 10 + i, relation: "original", party: { id: p, name: `P${p}` } })),
});
const mark = (event: number, party: number, m: Partial<LaneMark>): LaneMark =>
  ({ event, party, left: 1, right: 2, date: null, days_apart: null, hint: null, file: null, page: null, only: null, ...m });

test("a person's lane keeps only the events they gave an account of", () => {
  assert.deepEqual(saidEvents({ account: 4 }, [by(1, 4), by(2, 5), by(3)]).map((e) => e.id), [1]);
  assert.equal(saidEvents({ party: 4 }, [by(1, 4), by(2, 5)]).length, 2);
});

test("lane 1 is the base; without a person there, nothing is compared", () => {
  assert.deepEqual(comparedPeople([{ account: 4 }, { account: 5 }, {}, { account: 6 }]), [4, 5, 6]);
  assert.deepEqual(comparedPeople([{}, { account: 5 }, { account: 6 }]), []);
  assert.deepEqual(comparedPeople([{ account: 4 }, { account: 4 }]), []);
  assert.equal(marksUrl("C1", [4, 5]), "proceedings/C1/chronology?party=4&party=5&marks=4%2C5");
});

test("only here means one person and no other", () => {
  assert.equal(onlyPerson([mark(1, 5, { only: "left" })], [4, 5]), 4);
  assert.equal(onlyPerson([mark(1, 5, { only: "right" })], [4, 5]), 5);
  assert.equal(onlyPerson([mark(1, 5, { only: "left" }), mark(1, 6, { date: "same_date" })], [4, 5, 6]), null);
  assert.equal(onlyPerson([mark(1, 5, { only: "right" }), mark(1, 6, { only: "right" })], [4, 5, 6]), null);
  assert.equal(onlyPerson([mark(1, 5, { only: "right" })], [4, 5, 6]), 5);
  assert.equal(onlyPerson([], [4, 5]), null);
});

test("counts and differences come from the rows on screen", () => {
  const marks = marksByEvent([mark(1, 5, { date: "different_date", days_apart: 14 }), mark(1, 5, { date: "different_date", days_apart: 2 }),
    mark(2, 5, { only: "left" }), mark(3, 5, { date: "less_exact" }), mark(9, 5, { date: "different_date" })]);
  assert.equal(markCounts([{ id: 1 }, { id: 2 }, { id: 3 }], marks, [4, 5]), "3 events · 1 different date · 1 only on one side");
  const three = marksByEvent([mark(1, 5, { only: "left" }), mark(1, 6, { date: "same_date" }), mark(2, 5, { only: "left" }), mark(2, 6, { only: "left" })]);
  assert.equal(markCounts([{ id: 1 }, { id: 2 }], three, [4, 5, 6]), "2 events · 0 different dates · 1 only on one side");
  assert.deepEqual([1, 2, 3].map((id) => rowDiffers(marks.get(id)!, [])), [true, true, false]);
  assert.ok(rowDiffers([], [{ id: 1, relation: "competing", party: null }]), "a version a person marked competing");
});
