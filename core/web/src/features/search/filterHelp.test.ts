import assert from "node:assert/strict";
import test from "node:test";
import { FILTER_HELP } from "./filterHelp.ts";

const names = new Set(FILTER_HELP.flatMap((f) => [...f.example.matchAll(/([a-z]+):/g)].map((m) => m[1])));

test("every filter the server reads is explained with an example", () => {
  for (const name of ["person", "date", "before", "after", "element", "pattern", "relation", "binder", "page",
    "claim", "incident", "event", "has", "review", "kind"]) {
    assert.ok(names.has(name), name);
  }
  assert.ok(FILTER_HELP.some((f) => f.example === "has:shared-source"));
});

test("an example can be typed as it is written", () => {
  for (const { example, meaning } of FILTER_HELP) {
    assert.match(example, /^(?:[a-z]+:(?:"[^"]+"|[^\s"]+)(?: |$))+$/, example);
    assert.ok(meaning.endsWith(".") || /\d$/.test(meaning), meaning);
  }
});
