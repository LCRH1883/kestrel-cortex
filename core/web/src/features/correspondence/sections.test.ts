import assert from "node:assert/strict";
import test from "node:test";
import { keepOpenRow } from "../keepOpenRow.ts";
import { correspondenceSections, includeLinkedMessage, newestVisibleMessage } from "./sections.ts";

test("case sections preserve order and keep other correspondence accessible", () => {
  const rows = ["email", "fax", "letter", "email", "chat"].map((type, id) => ({ type, id }));
  assert.deepEqual(correspondenceSections(rows, "").map(({ title, rows }) => [title, rows.map(r => r.id)]),
    [["Letters", [2]], ["Email", [0, 3]], ["Other correspondence", [1, 4]]]);
});

test("empty sections respect the type filter", () => {
  const titles = (type: string) => correspondenceSections([], type).map(s => s.title);
  assert.deepEqual(titles(""), ["Letters", "Email"]);
  assert.deepEqual(titles("letter"), ["Letters"]);
  assert.deepEqual(titles("email"), ["Email"]);
  assert.deepEqual(titles("fax"), ["Other correspondence"]);
});

test("hiding a section keeps the source rows and explicit type filters available", () => {
  const rows = [{ type: "email" }, { type: "letter" }];
  const titles = (hidden: string[], type = "") => correspondenceSections(rows, type, hidden).map(s => s.title);
  assert.deepEqual(titles(["Email"]), ["Letters"]);
  assert.deepEqual(titles(["Letters"]), ["Email"]);
  assert.deepEqual(titles(["Email"], "email"), ["Email"]);
  assert.deepEqual(titles([]), ["Letters", "Email"]);
});

test("pin a filtered open item without changing the sorted matches or duplicating a visible item", () => {
  const source = [1, 2, 3].map(id => ({ id }));
  const matches = [source[2], source[0]];
  assert.deepEqual(keepOpenRow(source, matches, r => r.id === 2), [source[1], ...matches]);
  assert.equal(keepOpenRow(source, matches, r => r.id === 1), matches);
  assert.equal(keepOpenRow(source, matches, r => r.id === 4), matches);
  assert.deepEqual(keepOpenRow(source, [], r => r.id === 2), [source[1]]);
});

test("a linked email beyond the page carries its letters until the actual page loads", () => {
  const linked = { label: "M2", attached_letters: [{ label: "L1" }] };
  const page = [{ label: "M1", attached_letters: [] as { label: string }[] }];
  const rows = includeLinkedMessage(page, linked, false);
  assert.deepEqual(rows.flatMap(row => row.attached_letters), linked.attached_letters);
  assert.equal(includeLinkedMessage(rows, { ...linked }, false), rows);
  assert.equal(includeLinkedMessage(page, linked, true), page);
  assert.equal(includeLinkedMessage(page, undefined, false), page);
});

test("automatic selection skips hidden sections and prefers dated messages", () => {
  const mail = { type: "email", sent_at: "2026-05-02" };
  const letter = { type: "letter", sent_at: "2026-05-01" };
  const undated = { type: "letter", sent_at: null };
  const rows = [letter, mail, undated];
  assert.equal(newestVisibleMessage(rows, []), mail);
  assert.equal(newestVisibleMessage(rows, ["Email"]), letter);
  assert.equal(newestVisibleMessage(rows, ["Email", "Letters"]), undefined);
  assert.equal(newestVisibleMessage([undated], []), undated);
});
