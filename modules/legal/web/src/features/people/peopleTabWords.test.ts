// Run: node --test modules/legal/web/src/features/people/peopleTabWords.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { inPeopleTab, peopleTab, peopleTabCounts } from "./peopleTabWords.ts";

const role = (source: "party" | "case_role", r: string, code = "acme") => ({ source, role: r, case: { code } });
const PEOPLE = [
  { roles: [role("party", "plaintiff")] },
  { roles: [role("party", "witness")] },
  { roles: [role("case_role", "witness")] },
  { roles: [role("case_role", "lawyer")] },
  { roles: [role("party", "defendant", "other"), role("case_role", "witness", "acme")] },
];

describe("people tabs", () => {
  it("reads an unknown tab as Everyone", () => {
    assert.equal(peopleTab("witnesses"), "witnesses");
    assert.equal(peopleTab("things"), "everyone");
    assert.equal(peopleTab(null), "everyone");
  });

  it("puts a non-party witness under Witnesses, not Parties", () => {
    assert.equal(inPeopleTab(PEOPLE[1], "parties", "acme"), false);
    assert.equal(inPeopleTab(PEOPLE[1], "witnesses", "acme"), true);
  });

  it("only counts roles in the open case", () => {
    assert.equal(inPeopleTab(PEOPLE[4], "parties", "acme"), false);
    assert.equal(inPeopleTab(PEOPLE[4], "parties"), true);
  });

  it("counts each tab", () => {
    assert.deepEqual(peopleTabCounts(PEOPLE, "acme"), { everyone: 5, parties: 1, witnesses: 3 });
  });
});
