import assert from "node:assert/strict";
import { test } from "node:test";
import { leftOutLines } from "./assistLeftOutWords.ts";

test("nothing is said when nothing was left out", () => {
  assert.deepEqual(leftOutLines(undefined), []);
  assert.deepEqual(leftOutLines({ messages: [], names: 0 }), []);
});

test("messages, names and lines are counted in plain words", () => {
  assert.match(leftOutLines({ messages: [4] })[0], /in 1 message was not given/);
  assert.match(leftOutLines({ messages: [], names: 2 })[0], /2 names or titles are addressed to an AI and were not/);
  assert.match(leftOutLines({ lines: [3, 9] })[0], /Lines 3, 9 of the file are addressed .* those lines was sent/);
});
