import assert from "node:assert/strict";
import test from "node:test";
import {
  evidenceFlagKey, evidenceFlagsPath, flaggedEvidenceParams, readFlagFilters, readFlagPage, removesFlagNote, toggledImportance,
  type FlagFilters,
} from "./evidenceFlags.ts";

test("flag filters combine in the URL and survive pagination without leaking UI state to the API", () => {
  const filters: FlagFilters = {
    q: "arrival & pickup", importance: "critical", kind: "passage", label: "EV-0123",
    linked: "yes", direction: "contradicts", target: "P-12",
  };
  const location = flaggedEvidenceParams(filters, 3);
  assert.equal(location.get("view"), "flagged");
  assert.equal(readFlagPage(location), 3);
  assert.deepEqual(readFlagFilters(location), filters);
  const path = evidenceFlagsPath("CASE 1", { ...readFlagFilters(location), page: 3, page_size: 25 });
  assert.equal(path, "proceedings/CASE%201/evidence-flags?q=arrival+%26+pickup&importance=critical&kind=passage&label=EV-0123&linked=yes&direction=contradicts&target=P-12&page=3&page_size=25");
  assert.equal(flaggedEvidenceParams({ ...filters, q: "new" }).has("page"), false);
});

test("flag URLs ignore unsupported choices and normalize text parameters", () => {
  const location = new URLSearchParams("q=+note+&kind=pdf&linked=1&importance=urgent&direction=both&target=+P9+&page=0");
  assert.deepEqual(readFlagFilters(location), {
    q: "note", kind: undefined, linked: undefined, importance: undefined, label: undefined, direction: undefined, target: "P9",
  });
  for (const value of ["0", "", "-2", "2.5", "1e3", "Infinity", "999999999999999999"]) {
    assert.equal(readFlagPage(new URLSearchParams({ page: value })), 1);
  }
});

test("the toggle flags as Important and clears any existing rating", () => {
  assert.equal(toggledImportance(null), "important");
  for (const rating of ["critical", "important", "potential", "background"] as const) {
    assert.equal(toggledImportance(rating), null);
  }
});

test("only clearing a flag with a saved note requires confirmation", () => {
  assert.equal(removesFlagNote(null, "Check this passage"), true);
  assert.equal(removesFlagNote(null, ""), false);
  assert.equal(removesFlagNote(null), false);
  assert.equal(removesFlagNote("critical", "Check this passage"), false);
});

test("the file and its different passages each have a distinct identity", () => {
  const keys = [evidenceFlagKey("EV-0123", null), evidenceFlagKey("EV-0123", 1), evidenceFlagKey("EV-0123", 2)];
  assert.equal(new Set(keys).size, 3);
});
