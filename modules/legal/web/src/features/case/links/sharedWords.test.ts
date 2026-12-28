import assert from "node:assert/strict";
import { test } from "node:test";
import type { SharedEvidenceRow } from "@caseorg/api-client/linkedCases";
import { sharedLine, useWords, whereThere } from "./sharedWords.ts";

const there = (over = {}): SharedEvidenceRow["there"][number] => ({
  label: "EV-0004", basis: "copy_sent", basis_label: "Copy sent to C3", other_version: false,
  copied_at: "2026-12-18T10:00:00Z", flags: [], uses: [], more: 0, ...over,
});
const row = (over = {}): SharedEvidenceRow => ({
  label: "EV-0062", title: "Owners' bulletin", kind: "html", file_name: "bulletin.html", basis: "copy_sent",
  basis_label: "Copy sent to C3", other_version: false, here: { uses: [], more: 0 }, there: [there()], differs: [], ...over,
});
const date = () => "18 Dec 2026";

test("a use reads as words before the claim's number", () => {
  assert.equal(useWords({ direction: "supports", direction_label: "Supports" }), "Supports");
  assert.equal(useWords({ direction: "context", direction_label: "Context" }), "Context for");
});

test("the line under a title names each mark once", () => {
  assert.equal(sharedLine(row(), "C3"), "Copy sent to C3");
  const flags = ["Not for court in C3"];
  assert.equal(sharedLine(row({ basis_label: "Same file", other_version: true, there: [there({ flags }), there({ flags })] }), "C3"),
    "Same file · Not for court in C3 · C3 has another version");
});

test("the panel says how the item got to the other case and its number there", () => {
  assert.equal(whereThere(there(), "C3", date), "Copy sent to C3 on 18 Dec 2026, where it is EV-0004.");
  assert.equal(whereThere(there({ basis: "copy_received", basis_label: "Copy received from C3" }), "C3", date),
    "Copy received from C3 on 18 Dec 2026. In C3 it is EV-0004.");
  assert.equal(whereThere(there({ basis: "same_file", basis_label: "Same file", copied_at: null }), "C3", date),
    "Same file. In C3 it is EV-0004.");
  assert.equal(whereThere(there({ basis: "same_email", basis_label: "Same email, saved separately", copied_at: null }), "C3", date),
    "Same email, saved separately. In C3 it is EV-0004.");
});
