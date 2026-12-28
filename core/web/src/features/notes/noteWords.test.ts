import assert from "node:assert/strict";
import { test } from "node:test";
import { inView, linkedToAny, linkGroups, linkName, noteDate, titleFrom, wallInput, withoutTitle } from "./noteWords.ts";

const link = (key: string, group: string) => ({ key, group, title: key, url: "/" });
const rows = [
  { id: 1, archived_at: null, links: [link("claim:A2", "Claims"), link("evidence:1", "Evidence"), link("evidence:2", "Evidence")] },
  { id: 2, archived_at: null, links: [] },
  { id: 3, archived_at: "2026-01-01", links: [link("claim:A3", "Claims")] },
];
const ids = (list: { id: number }[]) => list.map((n) => n.id);

test("a note carries the date set on it, else the date it was written", () => {
  assert.equal(noteDate({ noted_at: "a", created_at: "b" }), "a");
  assert.equal(noteDate({ noted_at: null, created_at: "b" }), "b");
});

test("each view holds the right notes, and archived ones only show under Archived", () => {
  assert.deepEqual(ids(inView(rows, "all")), [1, 2]);
  assert.deepEqual(ids(inView(rows, "archived")), [3]);
});

test("a note counts once per kind of record it is linked to", () => {
  assert.deepEqual(linkGroups(rows).map((g) => [g.value, g.count]), [["Claims", 2], ["Evidence", 1], ["none", 1]]);
  assert.deepEqual(ids(linkedToAny(rows, ["Evidence"])), [1]);
  assert.deepEqual(ids(linkedToAny(rows, ["none"])), [2]);
  assert.deepEqual(ids(linkedToAny(rows, [])), [1, 2, 3]);
});

test("a note without a title takes its first words, without the formatting", () => {
  assert.equal(titleFrom("\n## Call with **the clerk**\nMore"), "Call with the clerk");
  assert.equal(titleFrom("- [ ] See [EV-1](/c/X/read/EV-1) \\#2"), "See EV-1 #2");
  assert.equal(titleFrom("---\n\n"), "");
  const long = titleFrom("word ".repeat(40));
  assert.ok(long.length <= 81 && long.endsWith("word…"));
});

test("an older note does not show its title twice", () => {
  const text = (title: string, content: string) => withoutTitle({ title, content }).content;
  assert.equal(text("Call", "# Call\n\n> Words\n"), "> Words\n");
  assert.equal(text("Call", "# Call"), "");
  assert.equal(text("Call", "# Call the clerk\n\nWords"), "# Call the clerk\n\nWords");
  assert.equal(text("Call", "Words\n# Call"), "Words\n# Call");
  assert.equal(text("", "# \n\nWords"), "# \n\nWords");
});

test("a record is named by its reference and title, once each", () => {
  assert.equal(linkName({ reference: "EV-1", title: "Letter" }), "EV-1 Letter");
  assert.equal(linkName({ reference: "A2", title: "A2" }), "A2");
  assert.equal(linkName({ title: "Dana Roe" }), "Dana Roe");
});

test("date and time field value", () => {
  assert.equal(wallInput({ y: 2026, mo: 3, d: 4, h: 9, mi: 5 }), "2026-03-04T09:05");
  assert.equal(wallInput(null), "");
});
