// Run: node --test modules/legal/web/src/features/case/people/roleTabs.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { inRoleTab, matchesRole } from "./roleTabs.ts";

test("every person is on All and on exactly one of Witnesses, Experts and Others", () => {
  for (const role of ["witness", "expert", "custodian", "mentioned"]) {
    const r = { role, is_current: true };
    assert.equal(inRoleTab(r, "all"), true);
    assert.equal((["witness", "expert", "other"] as const).filter((t) => inRoleTab(r, t)).length, 1);
  }
});

test("a lawyer is either acting now or no longer acting", () => {
  assert.equal(inRoleTab({ role: "lawyer", is_current: false }, "now"), false);
  assert.equal(inRoleTab({ role: "lawyer", is_current: false }, "past"), true);
});

test("search reads the name, the description and the notes", () => {
  const r = { title: "Neighbour", note: "Saw the seams lift", person: { name: "Rosa Delgado" } };
  for (const q of ["", "delgado", "NEIGH", "seams"]) assert.equal(matchesRole(r, q), true);
  assert.equal(matchesRole(r, "invoice"), false);
});

test("search also finds the claims someone is tied to", () => {
  const r = { title: "", note: "", person: { name: "Rosa Delgado" } };
  const claims = [{ local_id: "A12", title: "Contractor told to stop work" }];
  assert.equal(matchesRole(r, "a12", claims), true);
  assert.equal(matchesRole(r, "stop work", claims), true);
  assert.equal(matchesRole(r, "a12"), false);
});

test("nobody is said to have no statement before that is known", () => {
  const r = { role: "witness", is_current: true };
  assert.equal(inRoleTab(r, "nostatement"), false);
  assert.equal(inRoleTab(r, "nostatement", 0), true);
  assert.equal(inRoleTab(r, "nostatement", 2), false);
});
