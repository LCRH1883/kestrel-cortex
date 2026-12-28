// Run: node --test core/web/src/features/chats/timeline/rows.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { sameReadings, sliceBounds, buildRows, duration, messageIndex, rowAtOrAfter, zonedToUtc, type Row, type RowColumn, type RowMessage } from "./rows.ts";

let seqs: Record<number, number> = {};
/** A synthetic message in column `col` at an ISO instant. */
function msg(col: number, at: string): RowMessage {
  seqs[col] = (seqs[col] ?? 0) + 1;
  return { id: `${col}:${seqs[col]}`, col, seq: seqs[col], at };
}
/** Columns whose coverage is their first and last message in `ms`. */
function cols(n: number, ms: RowMessage[]): RowColumn[] {
  return Array.from({ length: n }, (_, col) => {
    const mine = ms.filter((m) => m.col === col);
    return { col, coverage_start: mine[0]?.at ?? null, coverage_end: mine[mine.length - 1]?.at ?? null };
  });
}
const sorted = (ms: RowMessage[]) =>
  [...ms].sort((a, b) => Date.parse(a.at) - Date.parse(b.at) || a.col - b.col || a.seq - b.seq);
const UTC = { grouping: "minute" as const, gapMinutes: 360, tz: "UTC" };
const kinds = (rows: Row[]) => rows.map((r) => r.kind);
const msgRows = (rows: Row[]) => rows.filter((r) => r.kind === "msgs");

describe("buildRows", () => {
  it("shows an empty band with the time and length until the column's next message", () => {
    seqs = {};
    const ms = sorted([
      msg(0, "2026-03-03T09:15:00Z"),
      msg(1, "2026-03-03T09:20:00Z"),
      msg(1, "2026-03-03T11:00:00Z"),
      msg(1, "2026-03-03T13:00:00Z"),
      msg(0, "2026-03-03T15:02:00Z"),
    ]);
    const rows = msgRows(buildRows(ms, cols(2, ms), UTC));
    assert.equal(rows.length, 5);
    const c0 = rows.slice(1, 4).map((r) => r.cells[0]);
    assert.ok(c0.every((c) => c.kind === "none"));
    assert.equal(c0[0].kind === "none" && c0[0].first, true);
    assert.equal(c0[1].kind === "none" && c0[1].first, false);
    const band = c0[0].kind === "none" ? c0[0].band : null;
    assert.equal(band?.label, "no messages until 15:02 (5 h 47 m)");
    assert.equal(band?.until, "2026-03-03T15:02:00Z");
    // The same band object runs through every row, so a sticky label can find it.
    assert.ok(rows.slice(1, 4).every((r) => r.bands[0] === band));
    assert.equal(rows[0].bands[0], null);
    assert.equal(rows[4].bands[0], null);
  });

  it("marks rows before a column's first and after its last message as outside the export", () => {
    seqs = {};
    const ms = sorted([
      msg(0, "2026-03-01T10:00:00Z"),
      msg(0, "2026-03-09T10:00:00Z"),
      msg(1, "2026-03-09T12:00:00Z"),
      msg(1, "2026-03-10T09:00:00Z"),
      msg(0, "2026-03-10T10:00:00Z"),
      msg(1, "2026-03-11T08:00:00Z"),
    ]);
    const rows = msgRows(buildRows(ms, cols(2, ms), { ...UTC, gapMinutes: 100000 }));
    const before = rows[0].cells[1];
    assert.equal(before.kind, "outside");
    assert.equal(before.kind === "outside" && before.band.side, "before");
    assert.equal(before.kind === "outside" && before.band.label, "outside this export (starts 9 Mar 2026)");
    assert.equal(rows[1].cells[1].kind === "outside" && rows[1].cells[1].first, false);
    const after = rows[5].cells[0];
    assert.equal(after.kind === "outside" && after.band.label, "outside this export (ended 10 Mar 2026)");
    assert.equal(after.kind === "outside" && after.band.side, "after");
  });

  it("treats a column with no dated messages as outside throughout", () => {
    seqs = {};
    const ms = [msg(0, "2026-03-01T10:00:00Z")];
    const rows = msgRows(buildRows(ms, [...cols(1, ms), { col: 1, coverage_start: null, coverage_end: null }], UTC));
    const c = rows[0].cells[1];
    assert.equal(c.kind === "outside" && c.band.label, "outside this export (no dated messages)");
  });

  it("puts messages of different columns in the same minute on one row, marked, each in seq order", () => {
    seqs = {};
    const a1 = msg(0, "2026-03-03T14:03:05Z");
    const a2 = msg(0, "2026-03-03T14:03:40Z");
    const b1 = msg(1, "2026-03-03T14:03:00Z");
    const ms = sorted([a1, a2, b1]);
    const rows = msgRows(buildRows(ms, cols(2, ms), UTC));
    assert.equal(rows.length, 1);
    assert.equal(rows[0].same, "minute");
    assert.deepEqual(rows[0].cells.map((c) => (c.kind === "msgs" ? c.messages.map((m) => m.id) : c.kind)), [
      ["0:1", "0:2"],
      ["1:1"],
    ]);
    assert.equal(rows[0].time, "14:03");
  });

  it("does not mark a row with one column as same minute", () => {
    seqs = {};
    const ms = [msg(0, "2026-03-03T14:03:05Z"), msg(0, "2026-03-03T14:03:40Z")];
    const rows = msgRows(buildRows(ms, cols(2, [...ms, msg(1, "2026-03-03T14:00:00Z")]), UTC));
    assert.equal(rows[0].same, null);
  });

  it("strict grouping gives every message its own row and never a same-time marker", () => {
    seqs = {};
    const ms = sorted([msg(0, "2026-03-03T14:03:00Z"), msg(1, "2026-03-03T14:03:00Z"), msg(0, "2026-03-03T14:03:00Z")]);
    const rows = msgRows(buildRows(ms, cols(2, ms), { ...UTC, grouping: "strict" }));
    assert.equal(rows.length, 3);
    assert.ok(rows.every((r) => r.same === null));
    assert.deepEqual(rows.map((r) => r.key), ["s:0:1", "s:0:2", "s:1:1"]);
    // Same instant as a column's first or last message, but on another row: still outside.
    assert.equal(rows[0].cells[1].kind === "outside" && rows[0].cells[1].band.side, "before");
    assert.equal(rows[2].cells[0].kind === "outside" && rows[2].cells[0].band.side, "after");
  });

  it("puts one silence divider across all columns only when the pause is longer than the threshold", () => {
    seqs = {};
    const exact = sorted([msg(0, "2026-03-03T08:00:00Z"), msg(1, "2026-03-03T14:00:00Z")]);
    assert.ok(!kinds(buildRows(exact, cols(2, exact), UTC)).includes("silence"));
    seqs = {};
    const longer = sorted([msg(0, "2026-03-03T08:00:00Z"), msg(1, "2026-03-03T14:01:00Z")]);
    const rows = buildRows(longer, cols(2, longer), UTC);
    assert.deepEqual(kinds(rows), ["day", "msgs", "silence", "msgs"]);
    const s = rows[2];
    assert.equal(s.kind === "silence" && s.label, "6 h 1 m with no messages in any chat");
    seqs = {};
    const days = sorted([msg(0, "2026-03-01T08:00:00Z"), msg(0, "2026-03-04T12:00:00Z")]);
    const dr = buildRows(days, cols(1, days), UTC);
    assert.deepEqual(kinds(dr), ["day", "msgs", "silence", "day", "msgs"]);
    assert.equal(dr[2].kind === "silence" && dr[2].label, "3 days 4 h with no messages in any chat");
  });

  it("divider rows carry the band that surrounds them", () => {
    seqs = {};
    const ms = sorted([msg(0, "2026-03-01T08:00:00Z"), msg(1, "2026-03-01T09:00:00Z"), msg(1, "2026-03-04T09:00:00Z"), msg(0, "2026-03-04T10:00:00Z")]);
    const rows = buildRows(ms, cols(2, ms), UTC);
    const sil = rows.find((r) => r.kind === "silence")!;
    // Column 0 is quiet from 1 Mar 08:00 until 4 Mar 10:00: the silence row is inside that band.
    assert.equal(sil.bands[0]?.kind, "none");
    assert.equal(sil.bands[0]?.label, "no messages until 4 Mar 2026 10:00 (3 days 2 h)");
    assert.equal(sil.bands[1], null);
  });

  it("places day dividers in the display zone, not UTC", () => {
    seqs = {};
    // 03:30 UTC on 4 Mar is still 3 Mar in Toronto (UTC-5).
    const ms = sorted([msg(0, "2026-03-03T20:00:00Z"), msg(0, "2026-03-04T03:30:00Z"), msg(0, "2026-03-04T05:30:00Z")]);
    const utcDays = buildRows(ms, cols(1, ms), { ...UTC, gapMinutes: 10000 }).filter((r) => r.kind === "day");
    assert.deepEqual(utcDays.map((r) => r.kind === "day" && r.day), ["2026-03-03", "2026-03-04"]);
    const to = buildRows(ms, cols(1, ms), { ...UTC, gapMinutes: 10000, tz: "America/Toronto" });
    const toDays = to.filter((r) => r.kind === "day");
    assert.deepEqual(toDays.map((r) => r.kind === "day" && r.label), ["Tue 3 Mar 2026", "Wed 4 Mar 2026"]);
    assert.equal(to.findIndex((r) => r.kind === "day" && r.day === "2026-03-04"), 3);
    assert.deepEqual(msgRows(to).map((r) => r.time), ["15:00", "22:30", "00:30"]);
  });

  it("handles a day when the clock changes (Toronto, 8 Mar 2026, 23 hours long)", () => {
    seqs = {};
    const ms = sorted([
      msg(0, "2026-03-08T05:30:00Z"), // 00:30 EST
      msg(0, "2026-03-08T06:59:00Z"), // 01:59 EST
      msg(0, "2026-03-08T07:00:00Z"), // 03:00 EDT
      msg(0, "2026-03-09T03:59:00Z"), // 23:59 EDT, still 8 Mar
      msg(0, "2026-03-09T04:00:00Z"), // 00:00 9 Mar
    ]);
    const opts = { grouping: "minute" as const, gapMinutes: 100000, tz: "America/Toronto" };
    const rows = buildRows(ms, cols(1, ms), opts);
    assert.deepEqual(
      rows.filter((r) => r.kind === "day").map((r) => r.kind === "day" && r.day),
      ["2026-03-08", "2026-03-09"],
    );
    assert.deepEqual(msgRows(rows).map((r) => r.time), ["00:30", "01:59", "03:00", "23:59", "00:00"]);
    // Hour grouping: 01:59 EST and 03:00 EDT are different hours.
    const hours = msgRows(buildRows(ms, cols(1, ms), { ...opts, grouping: "hour" }));
    assert.deepEqual(hours.map((r) => r.time), ["00:00–00:59", "01:00–01:59", "03:00–03:59", "23:00–23:59", "00:00–00:59"]);
  });

  it("keeps the repeated hour of a fall-back night as two hour rows", () => {
    seqs = {};
    const ms = [msg(0, "2026-11-01T05:30:00Z"), msg(0, "2026-11-01T06:30:00Z")]; // 01:30 EDT, 01:30 EST
    const rows = msgRows(buildRows(ms, cols(1, ms), { grouping: "hour", gapMinutes: 360, tz: "America/Toronto" }));
    assert.equal(rows.length, 2);
    assert.deepEqual(rows.map((r) => r.time), ["01:00–01:59", "01:00–01:59"]);
  });

  it("groups by display-zone day and keeps row keys stable when earlier messages arrive", () => {
    seqs = {};
    const late = [msg(0, "2026-03-03T14:03:10Z"), msg(1, "2026-03-03T14:03:20Z")];
    const early = msg(0, "2026-03-03T14:03:01Z");
    const a = msgRows(buildRows(late, cols(2, late), UTC));
    const b = msgRows(buildRows(sorted([early, ...late]), cols(2, [early, ...late]), UTC));
    assert.equal(a[0].key, b[0].key);
    const days = msgRows(buildRows(sorted([early, ...late]), cols(2, late), { ...UTC, grouping: "day" }));
    assert.equal(days.length, 1);
    assert.equal(days[0].same, "day");
    assert.equal(days[0].time, "");
  });

  it("indexes messages and finds the row at a time", () => {
    seqs = {};
    const ms = sorted([msg(0, "2026-03-03T08:00:00Z"), msg(1, "2026-03-03T09:00:00Z"), msg(0, "2026-03-03T10:00:00Z")]);
    const rows = buildRows(ms, cols(2, ms), UTC);
    const idx = messageIndex(rows);
    assert.equal(rows[idx.get("1:1")!].kind, "msgs");
    assert.equal(rowAtOrAfter(rows, Date.parse("2026-03-03T08:30:00Z")), idx.get("1:1"));
    assert.equal(rowAtOrAfter(rows, Date.parse("2026-03-04T00:00:00Z")), rows.length);
  });
});

describe("zone helpers", () => {
  it("converts display-zone wall time to an instant, across clock changes", () => {
    const iso = (s: string) => new Date(zonedToUtc(s, "America/Toronto")!).toISOString();
    assert.equal(iso("2026-03-07T12:00"), "2026-03-07T17:00:00.000Z");
    assert.equal(iso("2026-03-08T02:30"), "2026-03-08T07:30:00.000Z"); // skipped: moved to 03:30 EDT
    assert.equal(iso("2026-11-01T01:30"), "2026-11-01T05:30:00.000Z"); // twice: the first one
    assert.equal(new Date(zonedToUtc("2026-07-01", "Asia/Kolkata")!).toISOString(), "2026-06-30T18:30:00.000Z");
    assert.equal(zonedToUtc("yesterday", "UTC"), null);
  });

  it("writes durations in words", () => {
    assert.equal(duration(47 * 60000), "47 m");
    assert.equal(duration((5 * 60 + 47) * 60000), "5 h 47 m");
    assert.equal(duration(24 * 3600000), "1 day");
    assert.equal(duration((3 * 24 + 4) * 3600000), "3 days 4 h");
  });
});

it("retains precise slice endpoints and distinguishes both repeated minutes", () => {
  const tz = "America/Vancouver";
  const selected = "2024-11-03T09:30:30.123Z";
  assert.deepEqual(sliceBounds("2024-11-03T01:30", tz, selected, true), [Date.parse(selected)]);
  assert.deepEqual(sliceBounds("2024-11-03T01:31", tz, selected, false),
    [Date.parse("2024-11-03T08:31Z"), Date.parse("2024-11-03T09:31Z")]);
  assert.deepEqual(sliceBounds("2024-03-10T02:30", tz, selected, false), []);
});

it("rejects pages from different readings, translations, clocks or column orders", () => {
  const a = { label: "A", version: 1, generation: 3, offset_seconds: 0, translation: { id: 1 } };
  const b = { ...a, label: "B" };
  assert.ok(sameReadings([a, b], [{ ...a }, b]));
  assert.ok(!sameReadings([a], [a, b]));
  assert.ok(!sameReadings([a, b], [b, a]));
  for (const change of [{ version: 2 }, { generation: 4 }, { offset_seconds: 60 }, { translation: { id: 2 } }]) {
    assert.ok(!sameReadings([a, b], [a, { ...b, ...change }]));
  }
});

describe("case scope folds", () => {
  const fold = (key: string, start: string | null, end: string | null, open = false) =>
    ({ key, status: "excluded" as const, name: "Holiday", start, end, counts: [2, 1], open });
  const twoDays = () => {
    seqs = {};
    return sorted([msg(0, "2026-03-03T09:00:00Z"), msg(1, "2026-03-05T09:00:00Z")]);
  };

  it("puts one row for a stretch between messages, instead of a pause divider", () => {
    const ms = twoDays();
    const rows = buildRows(ms, cols(2, ms), { ...UTC, folds: [fold("a", "2026-03-04T00:00:00Z", "2026-03-05T00:00:00Z")] });
    assert.deepEqual(kinds(rows), ["day", "msgs", "scope", "day", "msgs"]);
    const row = rows[2] as Extract<Row, { kind: "scope" }>;
    assert.equal(row.label, "Excluded · Holiday · 4 Mar 2026 00:00 – 5 Mar 2026 00:00 · 3 messages out of scope");
  });

  it("waits for the page that reaches a stretch at either edge", () => {
    const ms = twoDays();
    const before = fold("b", null, "2026-03-03T00:00:00Z");
    const after = fold("c", "2026-03-06T00:00:00Z", null);
    const opts = { ...UTC, folds: [before, after] };
    assert.deepEqual(kinds(buildRows(ms, cols(2, ms), { ...opts, hasBefore: true, hasAfter: true })).filter(k => k === "scope"), []);
    const all = buildRows(ms, cols(2, ms), opts);
    assert.equal(all[0].kind, "scope");
    assert.equal(all[all.length - 1].kind, "scope");
    assert.equal((all[0] as Extract<Row, { kind: "scope" }>).label.split(" · ")[2], "before 3 Mar 2026 00:00");
  });

  it("shows the stretches when every message is out of scope", () => {
    const rows = buildRows([], [], { ...UTC, folds: [fold("d", null, null)] });
    assert.deepEqual(kinds(rows), ["scope"]);
  });
});
