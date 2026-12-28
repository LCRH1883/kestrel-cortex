import assert from "node:assert/strict";
import test from "node:test";
import { preview, usedIn, usedInCase, withoutPassage, type UseLink } from "./itemUses.ts";

const link = (url: string): UseLink => ({ kind: "claim", reference: "", title: url, url, detail: "", locked: false });

test("the head line counts places, and says nothing it does not know", () => {
  assert.equal(usedIn({ groups: [], total: 7, incomplete: false }), "used in 7 places");
  assert.equal(usedIn({ groups: [], total: 1, incomplete: false }), "used in 1 place");
  assert.equal(usedIn({ groups: [], total: 0, incomplete: false }), undefined);
  assert.equal(usedIn({ groups: [], total: 7, incomplete: true }), undefined);
  assert.equal(usedIn(undefined), undefined);
});

test("Move to Trash says how many places, but no number for a list that is not whole", () => {
  assert.equal(usedInCase({ groups: [], total: 7, incomplete: false }), "Used in 7 places in this case");
  const locked = { kind: "binder", reference: "", title: "Trial record", url: "/b", detail: "tab 7", locked: true };
  const groups = [{ group: "court", heading: "Court papers and binders", links: [locked, { ...locked, locked: false }] }];
  assert.equal(usedInCase({ groups, total: 2, incomplete: false }), "Used in 2 places in this case, 1 locked");
  assert.equal(usedInCase({ groups: [], total: 7, incomplete: true }), "Used in this case");
  assert.equal(usedInCase({ groups: [], total: 0, incomplete: false }), undefined);
});

test("a claim already shown with its passage is not listed again", () => {
  const rows = withoutPassage([link("/c/C1/claims/A1"), link("/c/C1/claims/A2")], ["/c/C1/claims/A1", "/c/C1/claims/A1"]);
  assert.deepEqual(rows.map((r) => r.url), ["/c/C1/claims/A2"]);
});

test("a long group keeps every row, some behind Show all", () => {
  assert.deepEqual(preview([1, 2, 3]), { first: [1, 2, 3], rest: [] });
  assert.deepEqual(preview([1, 2, 3, 4]), { first: [1, 2, 3], rest: [4] });
});
