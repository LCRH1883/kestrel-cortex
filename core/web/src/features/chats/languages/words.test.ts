// Run: node --test core/web/src/features/chats/languages/words.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  choiceProblem,
  filterOptions,
  filterWords,
  inUseWords,
  languageList,
  languageMark,
  languageName,
  languageOptions,
  leftToTranslate,
  outdatedWords,
  sameLanguages,
  stateWords,
  type ChatLanguages,
} from "./words.ts";

const data = (over: Partial<ChatLanguages> = {}): ChatLanguages => ({
  available: true, detector: "lingua", version: "2.2.0", languages: ["en", "ko"], total: 1200, detected: 1200, pending: 0,
  counts: [{ language: "ko", count: 900 }, { language: "en", count: 150 }], mixed: 30, unknown: 120, stale: false, ...over,
});

describe("language words", () => {
  it("names a language in words", () => {
    assert.equal(languageName("ko"), "Korean");
    assert.equal(languageName("fr-CA"), "French");
    assert.equal(languageName("pt"), "Portuguese");
    assert.equal(languageMark(["ko"]), "Korean");
    assert.equal(languageMark(["ko", "en"]), "Korean + English");
    assert.equal(languageMark([]), "");
    assert.equal(languageMark(undefined), "");
  });

  it("offers only the languages the chat has, with counts", () => {
    assert.deepEqual(filterOptions(data()).map((o) => o.label), [
      "Any language", "Korean · 900", "English · 150", "More than one language · 30", "Too short to tell · 120",
    ]);
    assert.deepEqual(filterOptions(data({ mixed: 0, unknown: 0 })).map((o) => o.value), ["", "ko", "en"]);
    assert.deepEqual(filterOptions(data({ available: false })), []);
    assert.deepEqual(filterOptions(data({ detected: 0, counts: [] })), []);
    assert.deepEqual(filterOptions(undefined), []);
  });

  it("says the filter and the state in words", () => {
    assert.equal(filterWords("ko"), "in Korean");
    assert.equal(filterWords("mul"), "in more than one language");
    assert.equal(filterWords("unknown"), "too short to tell the language");
    assert.equal(stateWords(data()), "Told apart: English, Korean.");
    assert.equal(stateWords(data({ pending: 200 })), "200 of 1,200 messages not looked at yet.");
    assert.match(stateWords(data({ stale: true })), /detect again/);
    assert.match(stateWords(data({ available: false })), /not installed/);
  });

  it("counts what a layer still has to translate", () => {
    assert.equal(leftToTranslate({ total: 1200, same_language: 150 }, 1000), 50);
    assert.equal(leftToTranslate({ total: 1200 }, 1000), 200);
    assert.equal(leftToTranslate({ total: 10, same_language: 4 }, 9), 0);
  });
});

describe("the languages setting", () => {
  it("offers the detector's languages by name, with their code", () => {
    assert.deepEqual(languageOptions(["ko", "en", "fr"]), [
      { value: "en", label: "English (en)" },
      { value: "fr", label: "French (fr)" },
      { value: "ko", label: "Korean (ko)" },
    ]);
    assert.deepEqual(languageOptions([]), []);
    assert.equal(languageList(["ko", "en"]), "Korean, English");
  });

  it("compares choices as sets and needs two languages", () => {
    assert.equal(sameLanguages(["ko", "en"], ["en", "ko"]), true);
    assert.equal(sameLanguages(["ko", "en"], ["en", "ko", "fr"]), false);
    assert.equal(sameLanguages([], []), true);
    assert.equal(choiceProblem(["en", "ko"]), null);
    assert.match(choiceProblem(["en"]) ?? "", /at least two/);
    assert.match(choiceProblem(["en", "en"]) ?? "", /at least two/);
  });

  it("says what is told apart and where the list comes from", () => {
    assert.equal(inUseWords({ in_use: ["en", "ko"], is_set: false, updated_by: null }), "Told apart now: English, Korean (the default of this installation).");
    assert.equal(inUseWords({ in_use: ["en", "fr"], is_set: true, updated_by: "tester" }), "Told apart now: English, French (chosen here by tester).");
    assert.equal(inUseWords({ in_use: ["en", "fr"], is_set: true, updated_by: null }), "Told apart now: English, French (chosen here).");
  });

  it("says how many chats carry marks made with another list", () => {
    assert.equal(outdatedWords({ chats: 0, outdated: 0 }), "No chat has been read yet.");
    assert.equal(outdatedWords({ chats: 1, outdated: 0 }), "The language marks of the one chat read so far were made with this list.");
    assert.equal(outdatedWords({ chats: 12, outdated: 0 }), "The language marks of all 12 chats read so far were made with this list.");
    assert.equal(outdatedWords({ chats: 12, outdated: 1 }), "1 of 12 chats carries language marks made with another list.");
    assert.equal(outdatedWords({ chats: 12, outdated: 5 }), "5 of 12 chats carry language marks made with another list.");
  });
});
