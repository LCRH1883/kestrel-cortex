import assert from "node:assert/strict";
import test from "node:test";
import {
  buildProposalsQueryString,
  canReviewProposal,
  formatPayloadJson,
  parseEditablePayload,
  proposalKindLabel,
  proposalStatusBadgeClass,
  proposalStatusLabel,
} from "./proposals.ts";

test("proposalKindLabel and proposalStatusLabel format known and unknown values", () => {
  assert.equal(proposalKindLabel("claim"), "Claim / issue");
  assert.equal(proposalKindLabel("evidence_use"), "Evidence use");
  assert.equal(proposalKindLabel("custom_kind"), "custom_kind");

  assert.equal(proposalStatusLabel("pending"), "Pending");
  assert.equal(proposalStatusLabel("accepted"), "Accepted");
  assert.equal(proposalStatusBadgeClass("accepted"), "ai-badge-approved");
  assert.equal(proposalStatusBadgeClass("rejected"), "ai-badge-rejected");
  assert.equal(proposalStatusBadgeClass("pending"), "ai-badge-candidate");
});

test("canReviewProposal only allows pending proposals", () => {
  assert.equal(canReviewProposal({ status: "pending" }), true);
  assert.equal(canReviewProposal({ status: "accepted" }), false);
  assert.equal(canReviewProposal({ status: "rejected" }), false);
  assert.equal(canReviewProposal(null), false);
});

test("parseEditablePayload validates JSON objects and rejects arrays/primitives", () => {
  const ok = parseEditablePayload(formatPayloadJson({ title: "Delay claim", local_id: "P1" }));
  assert.equal(ok.ok, true);
  if (ok.ok) {
    assert.equal(ok.value.title, "Delay claim");
    assert.equal(ok.value.local_id, "P1");
  }

  assert.equal(parseEditablePayload("").ok, false);
  assert.equal(parseEditablePayload("[1, 2]").ok, false);
  assert.equal(parseEditablePayload('"text"').ok, false);
  assert.equal(parseEditablePayload("{invalid").ok, false);
});

test("buildProposalsQueryString omits empty and 'all' kind filters", () => {
  assert.equal(buildProposalsQueryString({}), "");
  assert.equal(buildProposalsQueryString({ status: "pending", kind: "all" }), "?status=pending");
  assert.equal(
    buildProposalsQueryString({ status: "all", kind: "argument", runId: "run_123" }),
    "?status=all&kind=argument&run_id=run_123",
  );
});
