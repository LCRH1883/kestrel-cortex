import assert from "node:assert/strict";
import { test } from "node:test";
import { edgeText, linkReviewWords, MADE_BY_COURT, nodeFacts } from "../nodes/words.ts";
import type { ProofEdge, ProofNode, ProofNodeKind } from "../types.ts";
import { courtConnection } from "./connect.ts";
import { EMPTY_PINPOINT, pinpointBody, pinpointEmpty, pinpointReady } from "../../../applications/pinpoint.ts";

const node = (kind: ProofNodeKind, id: number, extra: Partial<ProofNode> = {}): ProofNode => ({
  id: `${kind}:${id}`, kind, label: `${kind} ${id}`, flags: [], record: { type: kind, id }, ...extra,
});

test("only a ruling says it was made by the court, and it never has a review state", () => {
  const ruling = nodeFacts(node("ruling", 1, { detail: { kind_label: "Court finding of fact" } }), []);
  assert.equal(ruling.kind, "Court finding of fact");
  assert.ok(ruling.tags.includes(MADE_BY_COURT));
  assert.equal(ruling.review, null);
  for (const kind of ["prop", "inference", "element", "relief", "claim"] as ProofNodeKind[]) {
    const f = nodeFacts(node(kind, 2, { review_status: "reviewed" }), []);
    assert.ok(![f.kind, ...f.tags].join(" ").includes("court"), kind);
  }
});

test("a reviewed ruling link still reads as a link", () => {
  const e: ProofEdge = { id: "ruling:1", source: "ruling:1", target: "prop:2", kind: "RULING_ON", label: "", review_status: "reviewed", record: { type: "ruling_link", id: 1 } };
  assert.equal(edgeText(e), "court ruling linked to");
  assert.equal(linkReviewWords(e.review_status), "Link reviewed");
});

test("legal and factual bases read differently", () => {
  const e = (role: string): ProofEdge => ({ id: "reliefbasis:1", source: "a", target: "b", kind: "RELIEF_BASIS", label: "", role, record: { type: "relief_basis", id: 1 } });
  assert.equal(edgeText(e("legal")), "legal basis for");
  assert.equal(edgeText(e("factual")), "factual basis for");
});

test("a drawn line opens the same form in either direction", () => {
  const relief = node("relief", 3, { record: { type: "relief", id: 3, local_id: "R1" } });
  const ruling = node("ruling", 4);
  const want = { kind: "relief-link", relief: "R1", target: "element:5" };
  assert.deepEqual(courtConnection(relief, node("element", 5)), want);
  assert.deepEqual(courtConnection(node("element", 5), relief), want);
  assert.deepEqual(courtConnection(relief, ruling), { kind: "ruling-link", term: 4, target: "relief:3" });
  assert.equal(courtConnection(node("use", 6), ruling)?.kind, "refuse");
  assert.equal(courtConnection(node("inference", 6), relief)?.kind, "refuse");
  assert.equal(courtConnection(node("prop", 1), node("claim", 1)), null);
});

test("a ruling needs its document, a page or paragraph, and its scope", () => {
  const full = { source_version_id: 1, source_page: "", source_paragraph: "42", scope: "Liability" };
  assert.ok(pinpointEmpty(EMPTY_PINPOINT) && !pinpointReady(EMPTY_PINPOINT));
  assert.ok(pinpointReady(full));
  assert.ok(!pinpointReady({ ...full, source_paragraph: " " }));
  assert.ok(!pinpointReady({ ...full, scope: "" }));
  assert.ok(!pinpointReady({ ...full, source_version_id: null }));
  assert.equal(pinpointBody(full).source_page, null);
});
