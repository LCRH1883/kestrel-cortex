import assert from "node:assert/strict";
import { test } from "node:test";
import {
  includedLine, leftOutLine, leftOutText, noPlaceLine, noPlaceText, sourcesLine, toCheckLine, toCheckText,
} from "./checkWords.ts";

const passage = (label: string) => ({ anchor: 1, label, title: "Letter", version: 1, page: 2, where: "p. 2" });

test("one, many and none read as sentences", () => {
  assert.equal(includedLine({ unit: "event", count: 18, sources: 21 }), "18 events will be included");
  assert.equal(includedLine({ unit: "step", count: 1, sources: 1 }), "1 reasoning step will be included");
  assert.equal(includedLine({ unit: "proposition", count: 0, sources: 0 }), "No propositions will be included");
  assert.equal(sourcesLine(1), "1 passage cited.");
  assert.equal(sourcesLine(0), "No passages are cited.");
  assert.equal(leftOutLine(1), "1 record will be left out");
  assert.equal(noPlaceLine(4), "4 passages have no place in the binder edition");
  assert.equal(noPlaceLine(1), "1 passage has no place in the binder edition");
  assert.match(noPlaceText(1), /^It is cited by evidence number/);
  assert.equal(toCheckLine(2), "2 passages to check");
});

test("a private copy is never said to be for sharing", () => {
  assert.match(leftOutText(3, "shareable"), /^They rest on a source not cleared for sharing/);
  assert.match(leftOutText(1, "private"), /^It rests on a source you may not use here/);
});

test("files read again are named once each, up to three", () => {
  assert.equal(toCheckText([passage("EV-0044"), passage("EV-0044")]), "The text of EV-0044 was read again after it was cited.");
  assert.equal(toCheckText([passage("EV-1"), passage("EV-2"), passage("EV-3")]),
    "The text of EV-1, EV-2 and EV-3 was read again after it was cited.");
  assert.equal(toCheckText(["1", "2", "3", "4"].map(passage)), "The text of 4 files was read again after it was cited.");
});
