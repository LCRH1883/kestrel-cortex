// Run: node --test core/web/src/features/chats/timeline/layerChoice.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatLayerChoice,
  layersParam,
  parseLayerChoice,
  translationLine,
  translationWords,
  withLayer,
  withTranslationLine,
} from "./layerChoice.ts";

const SOURCES = ["EV-0001", "EV-0002", "EV-0003"];

describe("the layer shown per column (?tl=)", () => {
  it("reads label:layer pairs and drops what is not a column or not a layer id", () => {
    assert.deepEqual(parseLayerChoice("EV-0003:7,EV-0001:12", SOURCES), { "EV-0003": 7, "EV-0001": 12 });
    assert.deepEqual(parseLayerChoice("EV-0009:7,EV-0001:x,EV-0002:0,EV-0003:-1,:5,EV-0001", SOURCES), {});
    assert.deepEqual(parseLayerChoice("EV-0001:4,EV-0001:5", SOURCES), { "EV-0001": 4 });
    assert.deepEqual(parseLayerChoice(null, SOURCES), {});
  });

  it("keeps a label that itself has a colon", () => {
    assert.deepEqual(parseLayerChoice("A:B:3", ["A:B"]), { "A:B": 3 });
  });

  it("writes the URL in column order and round-trips", () => {
    const choice = { "EV-0003": 7, "EV-0001": 12 };
    assert.equal(formatLayerChoice(choice, SOURCES), "EV-0001:12,EV-0003:7");
    assert.deepEqual(parseLayerChoice(formatLayerChoice(choice, SOURCES), SOURCES), choice);
    assert.equal(formatLayerChoice({}, SOURCES), "");
  });

  it("gives the API one id per column, by position", () => {
    assert.equal(layersParam({ "EV-0003": 7, "EV-0001": 12 }, SOURCES), "12,,7");
    assert.equal(layersParam({ "EV-0002": 5 }, SOURCES), ",5,");
    assert.equal(layersParam({}, SOURCES), "");
    // A column moved: the choice follows the chat, not the position.
    assert.equal(layersParam({ "EV-0002": 5 }, ["EV-0002", "EV-0001"]), "5,");
    // A chat that is no longer a column is not sent.
    assert.equal(layersParam({ "EV-0009": 5 }, SOURCES), "");
  });

  it("sets and clears one column without touching the others", () => {
    const choice = { "EV-0001": 12 };
    assert.deepEqual(withLayer(choice, "EV-0002", 5), { "EV-0001": 12, "EV-0002": 5 });
    assert.deepEqual(withLayer(choice, "EV-0001", null), {});
    assert.deepEqual(choice, { "EV-0001": 12 });
  });
});

describe("a translation in words", () => {
  const t = { text: "I am late today", status: "candidate", status_label: "To review", method_label: "Local AI", note: "" };

  it("labels it with how it was made and whether it was checked", () => {
    assert.equal(translationWords(t), "Translation · Local AI · To review");
  });

  it("adds a labelled line under the copied original", () => {
    assert.equal(
      withTranslationLine("[10:05] Sam Lee: 오늘 늦어요", t),
      "[10:05] Sam Lee: 오늘 늦어요\n    [translation · Local AI · To review] I am late today",
    );
    const imported = { ...t, status: "approved", status_label: "Approved", method_label: "Imported file", note: "imported from a_trans.html (EV-0007 v1)" };
    assert.equal(translationLine(imported), "    [translation · Imported file · Approved · imported from a_trans.html (EV-0007 v1)] I am late today");
    assert.equal(translationLine({ ...t, text: "one\ntwo" }), "    [translation · Local AI · To review] one\n    two");
  });

  it("copies nothing for no translation or a rejected one", () => {
    assert.equal(withTranslationLine("[10:05] Sam Lee: hello", null), "[10:05] Sam Lee: hello");
    assert.equal(translationLine({ ...t, status: "rejected", status_label: "Rejected" }), null);
    assert.equal(translationLine(undefined), null);
  });
});
