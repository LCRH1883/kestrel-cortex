// Run: node --test modules/legal/web/src/features/analysis/documents/mentions.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  allowedNeverMatch,
  bulkPartyForGroup,
  groupLabel,
  groupSecondary,
  isBulkEligible,
  MENTION_KINDS,
  mentionLocation,
  mentionUrlParams,
  pendingTotal,
  precisionLabel,
  STATEMENT_KINDS,
  statusLabel,
  supportsOperation,
  unreadReasonLabel,
  type MentionGroup,
  type MentionRowData,
} from "./mentionsModel.ts";

function row(over: Partial<MentionRowData> = {}): MentionRowData {
  return {
    id: 1,
    kind: "name",
    group: "p10",
    status: "pending",
    segment: "",
    role: "mentioned",
    source: { item: 5, label: "EV-0001", version: 1, page: 2, block_key: "", locator: "page:2" },
    start: 0,
    end: 8,
    written: "Alex Kim",
    snippet: { before: "Met ", text: "Alex Kim", after: " today." },
    candidates: [{ id: 10, name: "Alex Kim" }],
    excluded: [],
    readings: [],
    precision: "",
    reason: "",
    decision: null,
    open: null,
    seen_before: false,
    ...over,
  };
}

describe("supportsOperation", () => {
  it("enforces document kinds and the 100-file cap separately for statements and mentions", () => {
    assert.equal(supportsOperation([{ version: { kind: "pdf" } }, { version: { kind: "markdown" } }], MENTION_KINDS), true);
    assert.equal(supportsOperation([{ version: { kind: "csv" } }], MENTION_KINDS), false);
    assert.equal(supportsOperation([{ version: { kind: "csv" } }], STATEMENT_KINDS), true);
    assert.equal(supportsOperation([{ version: { kind: "docx" } }], STATEMENT_KINDS), false);
    assert.equal(supportsOperation([], MENTION_KINDS), false);
    assert.equal(supportsOperation(Array.from({ length: 101 }, () => ({ version: { kind: "pdf" } })), MENTION_KINDS), false);
  });
});

describe("group and status formatting", () => {
  it("labels every group kind with visible words and role counts", () => {
    const person: MentionGroup = {
      key: "p10", kind: "person", people: [{ id: 10, name: "Alex Kim", role_label: "Witness" }], total: 3, pending: 2,
    };
    const shared: MentionGroup = {
      key: "s12345678", kind: "shared", people: [{ id: 10, name: "Alex Kim" }, { id: 11, name: "Jordan Kim" }], total: 2, pending: 1,
    };
    const unread: MentionGroup = { key: "u", kind: "unread", people: [], total: 1, pending: 0 };
    assert.equal(groupLabel(person), "Alex Kim");
    assert.equal(groupSecondary(person), "Witness · 2 to review · 3 total");
    assert.equal(groupLabel(shared), "Shared name (Alex Kim / Jordan Kim)");
    assert.equal(groupLabel(unread), "Not read");
    assert.equal(groupSecondary(unread), "1 block");
    assert.equal(pendingTotal([person, shared, unread]), 3);
    assert.equal(statusLabel("changed"), "Changed");
    assert.equal(statusLabel("open"), "Decide later");
    assert.equal(precisionLabel("day without year"), "Month and day (no year)");
    assert.match(unreadReasonLabel("not_nfc"), /unnormalized/i);
    assert.equal(mentionLocation(row().source), "Page 2");
    assert.equal(mentionLocation({ ...row().source, page: null, block_key: "sec-4" }), "Section sec-4");
  });
});

describe("bulk eligibility and rule-out rules", () => {
  it("allows bulk only for single-person groups with single-candidate pending rows", () => {
    const alex = { id: 10, name: "Alex Kim" };
    const jordan = { id: 11, name: "Jordan Kim" };
    const personGroup: MentionGroup = { key: "p10", kind: "person", people: [alex], total: 2, pending: 1 };
    const sharedGroup: MentionGroup = { key: "sabcdef12", kind: "shared", people: [alex, jordan], total: 1, pending: 1 };

    const pendingOne = row({ id: 1, candidates: [alex], status: "pending" });
    const decidedOne = row({ id: 2, candidates: [alex], status: "decided" });
    const ambiguous = row({ id: 3, candidates: [alex, jordan], status: "pending", group: "sabcdef12" });

    assert.equal(isBulkEligible(pendingOne, 10), true);
    assert.equal(isBulkEligible(decidedOne, 10), false);
    assert.equal(isBulkEligible(ambiguous, 10), false);
    assert.deepEqual(bulkPartyForGroup(personGroup, [pendingOne, decidedOne]), alex);
    assert.equal(bulkPartyForGroup(personGroup, [decidedOne]), null);
    assert.equal(bulkPartyForGroup(sharedGroup, [ambiguous]), null);
  });

  it("never offers the chosen linked person as a rule-out target", () => {
    const alex = { id: 10, name: "Alex Kim" };
    const jordan = { id: 11, name: "Jordan Kim" };
    const shared = row({ candidates: [alex, jordan] });
    assert.deepEqual(allowedNeverMatch(shared, "link", 10), [jordan]);
    assert.deepEqual(allowedNeverMatch(shared, "none_of_them", null), [alex, jordan]);
  });
});

describe("mentionUrlParams", () => {
  it("keeps view=names, strips defaults, and carries only opaque keys", () => {
    assert.deepEqual(mentionUrlParams({ job: "j1", status: "pending", cursor: "0" }), { view: "names", job: "j1" });
    assert.deepEqual(
      mentionUrlParams({ job: "j1", group: "s12345678", status: "changed", source: "7", cursor: "50", row: "55" }),
      { view: "names", job: "j1", group: "s12345678", status: "changed", source: "7", cursor: "50", row: "55" },
    );
  });
});
