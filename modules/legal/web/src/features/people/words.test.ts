// Run: node --test modules/legal/web/src/features/people/words.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { caseRoleSummary, monthName, namedInWords, roleNotes, rolesInWords, type RoleWords } from "./words.ts";

const role = (over: Partial<RoleWords>): RoleWords => ({
  case: { code: "acme", label: "Acme dispute" }, role_label: "Witness", side: "unknown", side_label: "Not known",
  status: "confirmed", status_label: "Confirmed", is_current: true, ...over,
});

describe("rolesInWords", () => {
  it("says the role and the case, and the side only when it is known", () => {
    assert.equal(rolesInWords([role({})]), "Witness in Acme dispute");
    assert.equal(
      rolesInWords([role({ role_label: "Lawyer", side: "opposing", side_label: "Opposing" }),
        role({ case: { code: "b", label: "Second dispute" }, status: "proposed", status_label: "Proposed" })]),
      "Lawyer (opposing) in Acme dispute · Witness (proposed) in Second dispute",
    );
  });
  it("marks a role that has ended, and a party taken off the claim", () => {
    assert.equal(rolesInWords([role({ is_current: false })]), "Witness (earlier) in Acme dispute");
    assert.equal(
      rolesInWords([role({ role_label: "Defendant", status: "removed", status_label: "Removed", is_current: false })]),
      "Defendant (removed) in Acme dispute",
    );
  });
});

describe("caseRoleSummary", () => {
  it("shows only concise role labels for the selected case without repeating case names", () => {
    const roles = [
      role({ case: { code: "c1", label: "Counter Claim" }, role_label: "Lawyer", side: "opposing", side_label: "Opposing" }),
      role({ case: { code: "c2", label: "Transfered Claim" }, role_label: "Defendant", side: "opposing", side_label: "Opposing" }),
      role({ case: { code: "c1", label: "Counter Claim" }, role_label: "Lawyer", side: "opposing", side_label: "Opposing" }),
    ];
    assert.equal(caseRoleSummary(roles, "c1"), "Lawyer");
    assert.equal(caseRoleSummary(roles, "c2"), "Defendant");
  });

  it("includes proposed, removed, or earlier markers concisely", () => {
    assert.equal(
      caseRoleSummary(
        [role({ case: { code: "c1", label: "Counter Claim" }, role_label: "Defendant", status: "proposed", status_label: "Proposed" })],
        "c1",
      ),
      "Defendant · proposed",
    );
    assert.equal(
      caseRoleSummary(
        [role({ case: { code: "c1", label: "Counter Claim" }, role_label: "Witness", is_current: false })],
        "c1",
      ),
      "Witness · earlier",
    );
  });
});

describe("namedInWords", () => {
  it("keeps confirmed names and names to review apart", () => {
    assert.equal(namedInWords({ confirmed: 0, candidate: 0 }), "");
    assert.equal(namedInWords({ confirmed: 1, candidate: 0 }), "named 1 time");
    assert.equal(namedInWords({ confirmed: 3, candidate: 2 }), "named 3 times, 2 more to review");
    assert.equal(namedInWords({ confirmed: 0, candidate: 1 }), "1 possible name to review");
  });
});

describe("monthName", () => {
  it("writes the month in words", () => {
    assert.equal(monthName("2024-03"), "March 2024");
    assert.equal(monthName("unknown"), "unknown");
  });
});

it("the line under a name lists what the role chip does not say, once", () => {
  const role = {
    case: { code: "C1", label: "Case" }, role_label: "Lawyer", side: "ours", side_label: "Our side", status: "confirmed",
    status_label: "Confirmed", is_current: true,
  };
  assert.equal(roleNotes([{ ...role, acts_for: ["Lee"], firm: "Arkwell Law" }]), "Acts for Lee · Arkwell Law");
  assert.equal(roleNotes([{ ...role, title: "Site manager" }, { ...role, title: "Site manager", is_current: false }]), "Site manager · Earlier");
  assert.equal(roleNotes([{ ...role, status: "proposed", status_label: "Proposed" }]), "Proposed");
});
