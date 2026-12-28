// Run: node --test modules/legal/web/src/features/case/groups/groupRows.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { groupNotes, treeOrder } from "./groupRows.ts";

const g = (id: number, parent_id: number | null = null) => ({ id, parent_id });

test("a group follows the group it sits inside; one inside a role group stays at the top level", () => {
  assert.deepEqual(treeOrder([g(3, 1), g(1), g(2), g(4, 99), g(5, 3)]).map((x) => x.id), [1, 3, 5, 2, 4]);
});

test("the line under a name says the defined term and where it sits", () => {
  const nameOf = (id: number) => (id === 1 ? "Northgate" : undefined);
  assert.equal(groupNotes({ defined_term: "the Staff", parent_id: 1 }, nameOf), "“the Staff” · Inside Northgate");
  assert.equal(groupNotes({ defined_term: "", parent_id: 7 }, nameOf), "");
});
