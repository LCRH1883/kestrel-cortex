import assert from "node:assert/strict";
import test from "node:test";
import { visibleTasks } from "./visibleTasks.ts";

test("the linked task stays visible even when no tasks match saved filters", () => {
  const task = { id: 1 };
  assert.deepEqual(visibleTasks([], task), { tasks: [task], pinned: true });
  assert.deepEqual(visibleTasks([{ id: 2 }], task), { tasks: [task, { id: 2 }], pinned: true });
});

test("matching or unavailable selections preserve the sorted list without duplicates", () => {
  const rows = [{ id: 2 }, { id: 1 }];
  for (const selected of [null, { id: 1 }]) {
    assert.deepEqual(visibleTasks(rows, selected), { tasks: rows, pinned: false });
  }
});
