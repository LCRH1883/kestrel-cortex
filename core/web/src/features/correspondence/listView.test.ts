import assert from "node:assert/strict";
import test from "node:test";
import {
  corrView, EMPTY_FILTERS, emptyListText, facetValue, filterParams, hiddenForView, loadedText, textPills, viewCounts, withFacet,
} from "./listView.ts";
import { correspondenceSections, newestVisibleMessage } from "./sections.ts";

test("an unknown or missing view opens All", () => {
  assert.equal(corrView("letters"), "letters");
  assert.equal(corrView("inbox"), "all");
  assert.equal(corrView(undefined), "all");
});

test("a tab hides every other section, and All hides none", () => {
  assert.deepEqual(hiddenForView("all"), []);
  assert.deepEqual(hiddenForView("letters"), ["Email", "Other correspondence"]);
  assert.deepEqual(hiddenForView("other"), ["Letters", "Email"]);
  const rows = [{ type: "letter" }, { type: "email" }, { type: "fax" }];
  assert.deepEqual(correspondenceSections(rows, "", hiddenForView("email")).map((s) => s.title), ["Email"]);
});

test("the newest message opened on entry belongs to the open tab", () => {
  const mail = { type: "email", sent_at: "2026-05-02" };
  const letter = { type: "letter", sent_at: "2026-05-01" };
  assert.equal(newestVisibleMessage([letter, mail], hiddenForView("letters")), letter);
  assert.equal(newestVisibleMessage([letter, mail], hiddenForView("all")), mail);
});

test("tab counts come from the sections and All is their sum", () => {
  assert.deepEqual(viewCounts({ Letters: 3, Email: 5 }), { all: 8, letters: 3, email: 5, other: 0 });
});

test("filter bar values round-trip to the stored filters", () => {
  const f = { ...EMPTY_FILTERS, type: "letter", has_attachment: true };
  assert.deepEqual(facetValue(f), { type: ["letter"], direction: [], has_attachment: ["1"], privilege: [], mark: [] });
  assert.equal(withFacet(f, "has_attachment", []).has_attachment, false);
  assert.equal(withFacet(f, "type", undefined).type, "");
  assert.equal(withFacet(f, "privilege", ["claimed"]).privilege, "claimed");
  assert.equal(withFacet(f, "mark", ["you"]).mark, "you");
  assert.equal(withFacet(f, "q", ["x"]), f);
});

test("text filters show as words, and counts say what is loaded", () => {
  const f = { ...EMPTY_FILTERS, from: " alice ", before: "2026-01-31" };
  assert.deepEqual(textPills(f), [
    { key: "from", text: "From: alice" }, { key: "before", text: "Sent on or before 31 Jan 2026" },
  ]);
  assert.equal(loadedText(200, 450), "200 of 450 messages loaded");
  assert.equal(loadedText(1, 1), "1 message");
  assert.equal(loadedText(0, undefined), "");
});

test("an empty list says why it is empty", () => {
  assert.equal(emptyListText("letters", { more: false, filtered: false }), "No letters yet.");
  assert.equal(emptyListText("other", { more: false, filtered: false }), "No other correspondence yet.");
  assert.equal(emptyListText("email", { more: false, filtered: true }), "No matches.");
  assert.equal(emptyListText("email", { more: true, filtered: true }), "None loaded yet.");
});

test("the recipient filter identifies every field that it searches", () => {
  assert.deepEqual(textPills({ ...EMPTY_FILTERS, to: "  Sam  " }), [{ key: "to", text: "To, Cc or Bcc: Sam" }]);
});

test("the mailbox and written entries use the same filters without local marks", () => {
  const params = new URLSearchParams(filterParams({
    ...EMPTY_FILTERS, q: '  cc:"K Lee" 서명 + ', mark: "overdue", from: " sam ", to: "   ",
    has_attachment: true, after: "2026", direction: "sent", type: "letter",
  }));
  assert.deepEqual(Object.fromEntries(params), {
    q: 'cc:"K Lee" 서명 +', from: "sam", has_attachment: "1", after: "2026", direction: "sent", type: "letter",
  });
  assert.equal(filterParams(EMPTY_FILTERS), "");
});
