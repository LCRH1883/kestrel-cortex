import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { toEditable, withAll, withTick } from "./amendmentRows.ts";
import { asksUser, grouped, kindWord, listed, pleadedAfter, whatHappens, whereText } from "./amendmentSummary.ts";
import type { CompareParagraphSummary, ParagraphMappingItem } from "./types.ts";

const para = (id: number, over: Partial<CompareParagraphSummary> = {}): CompareParagraphSummary => ({
  id, part: "Part 1", paragraph_number: String(id), text: `Text ${id}`, page_label: "", ...over,
});
const withClaim = (id: number, claim = id) =>
  para(id, { claim_links: [{ id: id * 10, claim_id: claim, local_id: `T${claim}`, role: "material_fact" }] });
const mapping = (id: number, kind: ParagraphMappingItem["kind"], oldP: CompareParagraphSummary | null,
                 newP: CompareParagraphSummary | null, over: Partial<ParagraphMappingItem> = {}): ParagraphMappingItem => ({
  id, family_id: 1, from_version_id: 1, to_version_id: 2, old_paragraph_id: oldP?.id ?? null, new_paragraph_id: newP?.id ?? null,
  old_paragraph: oldP, new_paragraph: newP, kind, status: "proposed", carry_links: false, summary: "", ...over,
});

describe("the comparison in plain words", () => {
  it("names each row and says where it was and is", () => {
    const [added, changed, struck, gone] = toEditable([
      mapping(1, "added", null, para(3)),
      mapping(2, "changed", para(3), para(4)),
      mapping(3, "removed", withClaim(4), null, { struck_in_pdf: true }),
      mapping(4, "removed", para(9), null),
    ]);
    assert.deepEqual([added, changed, struck, gone].map(kindWord), ["New", "Reworded", "Struck out", "Removed"]);
    assert.deepEqual([added, changed, struck].map(whereText), ["¶3", "was ¶3, now ¶4", "was ¶4"]);
    assert.equal(listed(["T1", "T2", "T3"]), "T1, T2 and T3");
  });

  it("says what a reworded paragraph takes with it", () => {
    let [row] = toEditable([mapping(1, "changed", withClaim(3), para(4), { carry_links: true })]);
    assert.equal(whatHappens(row), "Claim T3 moves to ¶4.");
    row = withAll(row, false);
    assert.equal(whatHappens(row), "Nothing moves to ¶4. Claim T3 stays with the earlier version.");
    assert.equal(whatHappens(withTick(row, "claims", 3, true)), "Claim T3 moves to ¶4.");
  });

  it("says what happens to the claims of a removed paragraph", () => {
    const [struck] = toEditable([mapping(1, "removed", withClaim(4), null, { struck_in_pdf: true })]);
    assert.match(whatHappens(struck), /^Claim T4 will be marked Struck out\. It stays in your list/);
    assert.equal(whatHappens({ ...struck, removed_disposition: "withdraw_orphaned_claims" }), "Claim T4 will be marked Withdrawn.");
    assert.match(whatHappens({ ...struck, removed_disposition: "review" }), /stays open, with a check added/);
  });

  it("leaves a claim alone when another paragraph of the new version still pleads it", () => {
    const rows = toEditable([
      mapping(1, "removed", withClaim(4, 7), null, { struck_in_pdf: true }),
      mapping(2, "unchanged", withClaim(5, 7), para(6), { carry_links: true }),
    ]);
    assert.deepEqual([...pleadedAfter(rows)], [7]);
    assert.equal(whatHappens(rows[0], pleadedAfter(rows)), "T7 stays as it is: another paragraph still pleads it.");
    assert.equal(whatHappens(rows[1]), "Its claims and answers carry over to ¶6.");
  });

  it("folds same-wording rows away and puts unsure ones first", () => {
    const rows = toEditable([
      mapping(1, "unchanged", para(1), para(1)),
      mapping(2, "renumbered", para(2), para(3)),
      mapping(3, "changed", para(3), para(4)),
      mapping(4, "uncertain", para(5), para(6)),
      mapping(5, "changed", withClaim(7), para(8)), // its claim is not proposed to move: ask
      mapping(6, "changed", withClaim(9), para(10), { carry_links: true }),
    ]);
    const g = grouped(rows, new Set(rows.filter(asksUser).map((r) => r.key)));
    assert.deepEqual([g.ask.map((r) => r.id), g.changed.map((r) => r.id), g.same.length], [[4, 5], [3, 6], 2]);
    assert.equal(whatHappens(rows[0]), "Nothing is linked to it.");
  });
});
