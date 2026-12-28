import assert from "node:assert/strict";
import test from "node:test";
import {
  candidateKey,
  linkedPeople,
  linkedThings,
  linkSuggestions,
  matchesQuery,
  mentioned,
  parseMentions,
  plainWording,
  type MentionOption,
} from "./mentions.ts";

const maria: MentionOption = { kind: "person", id: 1, name: "Maria Chen", short_name: "Chen" };
const dev: MentionOption = { kind: "person", id: 2, name: "Dev Patel" };
const calder: MentionOption = { kind: "organization", id: 3, name: "Calder Freight" };
const pier: MentionOption = { kind: "place", id: 1, name: "Pier 7 warehouse" };
const all = [maria, dev, calder, pier];

test("mentions of known names are parsed; unknown @words stay text", () => {
  const segs = parseMentions("@Maria Chen tells @dev patel the boxes are at @Pier 7 warehouse, not @Nobody.", all);
  assert.deepEqual(segs.filter((s) => "mention" in s).map((s) => ("mention" in s ? s.mention.name : "")),
    ["Maria Chen", "Dev Patel", "Pier 7 warehouse"]);
  assert.equal(plainWording("@Maria Chen tells @dev patel. Email: x@Chen", all), "Maria Chen tells dev patel. Email: x@Chen");
});

test("a person and a place with the same id stay separate, and each is listed once", () => {
  assert.deepEqual(mentioned("@Chen met @Maria Chen at @Pier 7 warehouse", all).map((o) => `${o.kind}:${o.id}`),
    ["person:1", "place:1"]);
});

test("a name must end at a word boundary, so @Dev Patelson is not Dev Patel", () => {
  assert.deepEqual(mentioned("@Dev Patelson", all), []);
});

test("the picker matches the start of any word in the name or short name", () => {
  assert.deepEqual(all.filter((o) => matchesQuery(o, "pat")).map((o) => o.name), ["Dev Patel"]);
  assert.deepEqual(all.filter((o) => matchesQuery(o, "chen")).map((o) => o.name), ["Maria Chen"]);
  assert.deepEqual(all.filter((o) => matchesQuery(o, "7 ware")).map((o) => o.name), ["Pier 7 warehouse"]);
  assert.equal(all.filter((o) => matchesQuery(o, "")).length, 4);
});

test("names found in the text are offered once, unless already linked or ignored", () => {
  const found = [
    { written: "Calder Freight", candidates: [{ party_id: 3, name: "Calder Freight" }] },
    { written: "calder freight", candidates: [{ party_id: 3, name: "Calder Freight" }] },
    { written: "Maria Chen", candidates: [{ party_id: 1, name: "Maria Chen" }] },
    { written: "Dev Patel", candidates: [{ party_id: 2, name: "Dev Patel" }] },
  ];
  assert.deepEqual(linkSuggestions(found, [maria], ["dev patel"]).map((f) => f.written), ["Calder Freight"]);
});

test("a place or thing found in the text is offered until it is linked", () => {
  const dock: MentionOption = { kind: "thing", id: 4, name: "Loading dock B", thing_kind: "place" };
  const found = [
    { written: "the dock", candidates: [{ thing_id: 4, name: "Loading dock B" }] },
    { written: "Maria Chen", candidates: [{ party_id: 1, name: "Maria Chen" }] },
  ];
  // A thing and a person with the same id are different records.
  assert.deepEqual(linkSuggestions(found, [{ ...maria, id: 4 }], []).map((f) => f.written), ["the dock", "Maria Chen"]);
  assert.deepEqual(linkSuggestions(found, [dock], []).map((f) => f.written), ["Maria Chen"]);
  assert.equal(candidateKey(found[0].candidates[0]), "thing:4");
  assert.deepEqual(linkedThings([maria, dock, calder]), [{ thing_id: 4 }]);
  assert.deepEqual(linkedPeople([maria, dock, calder]), [{ party_id: 1 }, { party_id: 3 }]);
});
