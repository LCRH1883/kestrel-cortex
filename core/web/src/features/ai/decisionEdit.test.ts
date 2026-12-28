import assert from "node:assert/strict";
import { test } from "node:test";
import { editFields, payloadFrom, tagList } from "./decisionEdit.ts";

test("a proposal's fields become text boxes and come back with their types", () => {
  const original = { title: "Site visit", day: 3, done: false, people: ["Kim", "Alex"], note: null };
  const fields = editFields(original);
  assert.deepEqual(fields.map((f) => f.kind), ["text", "number", "boolean", "json", "text"]);
  const back = payloadFrom(fields, original);
  assert.deepEqual(back, { ok: true, value: original });
  fields[0].text = "Site visit, morning";
  fields[1].text = "4";
  const edited = payloadFrom(fields, original);
  assert.ok(edited.ok);
  if (edited.ok) assert.deepEqual([edited.value.title, edited.value.day], ["Site visit, morning", 4]);
});

test("wrong values are refused with the field's name", () => {
  const original = { day: 3, done: true, people: ["Kim"] };
  const f = editFields(original);
  f[0].text = "three";
  assert.deepEqual(payloadFrom(f, original, (k) => k.toUpperCase()), { ok: false, error: "DAY must be a number." });
  const g = editFields(original);
  g[1].text = "maybe";
  assert.equal(payloadFrom(g, original).ok, false);
  const h = editFields(original);
  h[2].text = "[Kim";
  assert.deepEqual(payloadFrom(h, original), { ok: false, error: "people is not valid JSON." });
});

test("ids are not edited but go back with the rest, unless the name beside them changed", () => {
  const original = { party_id: 4, party_name: "Kim", anchor_uuid: "u-1", text: "No" };
  const fields = editFields(original);
  assert.deepEqual(fields.map((f) => f.key), ["party_name", "text"]);
  assert.deepEqual(payloadFrom(fields, original), { ok: true, value: original });
  fields[0].text = "Lee";
  assert.deepEqual(payloadFrom(fields, original), { ok: true, value: { party_name: "Lee", anchor_uuid: "u-1", text: "No" } });
});

test("tags are split on commas", () => {
  assert.deepEqual(tagList(" a, b ,, c "), ["a", "b", "c"]);
  assert.deepEqual(tagList(""), []);
});

test("evidence review edits direction and explanation only", () => {
  const fields = editFields({ link_basis: 1, role: "context", note: "Check the date", anchor_id: 5,
    proposition_id: 3, acquisition_id: 6, claim_local_ids: ["A1"] });
  assert.deepEqual(fields.map((field) => field.key), ["role", "note"]);
});
