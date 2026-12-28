import assert from "node:assert/strict";
import { test } from "node:test";
import { CHECK_WORDS, openCount, showsDetails, type CheckItem } from "./checkItems.ts";

const item = (over: Partial<CheckItem> = {}): CheckItem => ({ key: "a", state: "look", title: "3 records will be left out", ...over });

test("every mark has its own word", () => {
  const words = Object.values(CHECK_WORDS);
  assert.ok(words.every(Boolean));
  assert.equal(new Set(words).size, words.length);
});

test("details follow the line's own button", () => {
  const onClick = () => undefined;
  assert.equal(showsDetails(item()), false);
  assert.equal(showsDetails(item({ details: "EV-1" })), true);
  assert.equal(showsDetails(item({ details: "EV-1", link: { label: "Open", to: "/x" } })), true);
  assert.equal(showsDetails(item({ details: "EV-1", link: { label: "See them", onClick, open: false } })), false);
  assert.equal(showsDetails(item({ details: "EV-1", link: { label: "Hide", onClick, open: true } })), true);
});

test("only lines that are not ready are open", () => {
  assert.equal(openCount([item(), item({ state: "check" }), item({ state: "ready" })]), 2);
  assert.equal(openCount([]), 0);
});
