import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { clashingAnswers, needsLook, notMoved, toEditable, toInput, withAll, withKind, withTick } from "./amendmentRows.ts";
import type { CompareParagraphSummary, ParagraphMappingItem } from "./types.ts";

const para = (id: number, over: Partial<CompareParagraphSummary> = {}): CompareParagraphSummary => ({
  id, part: "Part 1", paragraph_number: String(id), text: `Text ${id}`, page_label: "", ...over,
});
const loaded = (id: number, stance = "denies") =>
  para(id, {
    claim_links: [{ id: id * 10, claim_id: id, local_id: `A${id}`, role: "material_fact" }],
    facts: [{ id, local_id: `P${id}`, title: "fact" }],
    responses: [{ id, party_id: 7, title: "Lee", stance, stance_label: stance }],
  });
const mapping = (id: number, kind: ParagraphMappingItem["kind"], oldP: CompareParagraphSummary | null,
                 newP: CompareParagraphSummary | null, over: Partial<ParagraphMappingItem> = {}): ParagraphMappingItem => ({
  id, family_id: 1, from_version_id: 1, to_version_id: 2, old_paragraph_id: oldP?.id ?? null, new_paragraph_id: newP?.id ?? null,
  old_paragraph: oldP, new_paragraph: newP, kind, status: "proposed", carry_links: false, summary: "", ...over,
});

describe("amendment comparison rows", () => {
  it("moves nothing by itself when the wording changed, and says what is left", () => {
    let [row] = toEditable([mapping(1, "changed", loaded(1), para(5))]);
    assert.partialDeepStrictEqual(toInput(row), { carry_links: false, carry_claim_ids: [], carry_fact_ids: [], carry_response_ids: [] });
    assert.deepEqual(notMoved([row]).get(1), ["A1", "P1", "Lee: denies"]);
    row = withTick(row, "facts", 1, true);
    assert.deepEqual(notMoved([row]).get(1), ["A1", "Lee: denies"]);
    assert.partialDeepStrictEqual(toInput(withAll(row, true)), { carry_links: true, carry_claim_ids: [1], carry_response_ids: [1] });
  });

  it("counts both halves of a split together", () => {
    const [a, b] = toEditable([mapping(1, "split", loaded(1), para(5)), mapping(2, "split", loaded(1), para(6))]);
    const rows = [withTick(a, "claims", 1, true), withTick(withTick(b, "facts", 1, true), "responses", 1, true)];
    assert.deepEqual(notMoved(rows).get(1), []);
  });

  it("flags one party's different answers to paragraphs that were joined", () => {
    const joined = para(5);
    const rows = toEditable([mapping(1, "merged", loaded(1, "admits"), joined), mapping(2, "merged", loaded(2, "denies"), joined)]);
    assert.equal(clashingAnswers(rows).size, 0);
    assert.deepEqual([...clashingAnswers(rows.map((r) => withAll(r, true)))], [5]);
  });

  it("asks for a look before withdrawing a claim that may still be pleaded", () => {
    const [row] = toEditable([mapping(1, "merged", loaded(1), para(5))]);
    const removed = { ...withKind(row, "removed"), removed_disposition: "withdraw_orphaned_claims" as const };
    assert.deepEqual(removed.similar.map((s) => s.label), ["Part 1 ¶ 5"]);
    assert.equal(needsLook(removed), true);
    assert.equal(needsLook({ ...removed, similar_checked: true }), false);
  });

  it("reopens a confirmed row with the links that are really there", () => {
    const newP = para(5, { claim_links: loaded(1).claim_links });
    const [row] = toEditable([mapping(1, "changed", loaded(1), newP, { status: "confirmed", carry_links: true })]);
    assert.deepEqual(row.picked, { claims: [1], facts: [], responses: [] });
  });
});

describe("an amended PDF's own marks", () => {
  it("proposes the links of a paragraph the PDF shows amended, and struck out for one it prints struck", () => {
    const [amended, gone, plain] = toEditable([
      mapping(1, "changed", loaded(1), para(5), { carry_links: true }),
      mapping(2, "removed", loaded(2), null, { removed_disposition: "review", struck_in_pdf: true }),
      mapping(3, "removed", loaded(3), null, { removed_disposition: "review" }),
    ]);
    assert.deepEqual(amended.picked, { claims: [1], facts: [1], responses: [1] });
    assert.equal(gone.removed_disposition, "strike_orphaned_claims");
    assert.equal(plain.removed_disposition, "review");
    assert.equal(toInput(gone).removed_disposition, "strike_orphaned_claims");
  });

  it("asks for a look before striking out a claim whose wording is still in the new version", () => {
    const [row] = toEditable([
      mapping(4, "removed", loaded(4), null, {
        removed_disposition: "review", struck_in_pdf: true, similar_new: [{ id: 9, label: "Part 1 ¶ 9", text: "Text 4" }],
      }),
    ]);
    assert.equal(needsLook(row), true);
    assert.equal(needsLook({ ...row, similar_checked: true }), false);
  });
});
