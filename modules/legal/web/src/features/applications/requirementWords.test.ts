import assert from "node:assert/strict";
import { test } from "node:test";
import { bodyOf, DIRECT, directOf, draftOf, problemOf } from "./requirementDraft.ts";
import { editedSuggestion, suggestionDate, suggestionDraft, suggestionMissing, suggestionPlace, suggestionWho, type OrderSuggestion } from "./orderSuggestion.ts";
import type { Requirement, ResultOption } from "./requirementTypes.ts";
import { dateOf, doneStatus, groupsOf, orderAndPlace, pastWords, requirementPath, stateOf } from "./requirementWords.ts";

const today = "2026-12-25";
let id = 0;
const row = (over: Partial<Requirement> = {}): Requirement => ({
  id: ++id, application: { id: 1, title: "Particulars" }, determination_id: 7, order: { family_id: 3, label: "Consent order" },
  order_name: "Consent order", term_number: 1, kind: "operative_term", summary: "", text: "The plaintiff shall file", bound: { id: 5, name: "Lee", side: "ours" },
  place: { version_id: 9, page: 1, paragraph: "2", reader: null, missing: false, warning: null }, due_date: null, due_basis: "",
  due_basis_note: "", due_counted_from: null, trigger_event: "", status: "active", status_label: "Active", state: "open", overdue: false,
  done_on: null, changed_by: null, notes: "", proof: null, task: null, source_quality: "entered_order",
  source_quality_label: "Entered order", ...over,
});
const theirs = { id: 6, name: "Northgate", side: "opposing" as const };
const read = (over: Partial<Requirement>, later?: Requirement) => {
  const r = row(over);
  const s = stateOf(r, today);
  return [...dateOf(r, today, later), s.text, s.note ?? ""];
};

test("each kind of requirement reads as the plan's table says", () => {
  assert.deepEqual(read({ due_date: "2027-01-08", due_basis: "court" }), ["8 Jan 2027", "In 14 days", "Not done yet", ""]);
  assert.deepEqual(read({ due_date: today, due_basis: "court" }), ["25 Dec 2026", "Written in the order", "Due today", ""]);
  assert.deepEqual(read({ due_date: "2026-12-11", due_basis: "court" }), ["11 Dec 2026", "Written in the order", "Overdue by 14 days", ""]);
  assert.deepEqual(read({ due_date: "2026-12-18", due_basis: "worked_out", bound: theirs }),
    ["18 Dec 2026", "Worked out by a person", "Overdue by 7 days", "Not recorded as done"]);
  assert.deepEqual(read({ state: "done", status: "complied", due_date: "2025-07-15", done_on: "2025-07-12" }),
    ["Due 15 Jul 2025", "Done 12 Jul 2025", "Done", ""]);
  assert.equal(read({ state: "done", status: "complied", due_date: "2025-07-15", done_on: "2025-07-18" })[2], "Done 3 days late");
  assert.deepEqual(read({ state: "done", status: "satisfied" }), ["Done, day not recorded", "", "Done", ""]);
  assert.deepEqual(read({ due_basis: "none" }), ["No date in the order", "", "Open", ""]);
  assert.deepEqual(read({ due_basis: "none", trigger_event: "After costs are assessed" }),
    ["No date yet", "After costs are assessed", "Not done yet", ""]);
  assert.deepEqual(read({}), ["Date not recorded", "", "Not done yet", ""]);
  assert.deepEqual(read({ state: "on_hold", status: "stayed", due_date: "2026-12-11" }).slice(2), ["On hold", ""]);
  assert.deepEqual(read({ status: "appealed", due_date: "2026-12-11" }).slice(2), ["Overdue by 14 days", "Under appeal"]);
  assert.equal(read({ status: "extended", due_date: "2027-01-08" })[3], "Extended");
  assert.equal(read({ due_basis: "none", due_date: "2027-01-08" })[1], "Check the date");
});

test("a changed requirement gives the old date and the new one, when the later order may be read", () => {
  const later = row({ due_date: "2026-12-11" });
  const old = { state: "changed" as const, status: "extended" as const, due_date: "2026-11-20" };
  assert.deepEqual(read({ ...old, changed_by: later.id }, later), ["Was 20 Nov 2026", "Now 11 Dec 2026", "More time given", ""]);
  assert.deepEqual(read(old), ["Was 20 Nov 2026", "", "More time given", ""]);
});

test("our side comes first, overdue before the rest, and done or changed ones stand apart", () => {
  const late = row({ due_date: "2026-12-20", overdue: true });
  const held = row({ due_date: "2026-01-01", state: "on_hold", status: "stayed" });
  const undated = row();
  const nobody = row({ bound: null, due_date: "2027-01-01" });
  const done = row({ state: "done", status: "complied" });
  const changed = row({ state: "changed", status: "varied" });
  const g = groupsOf([undated, changed, held, nobody, done, late]);
  assert.deepEqual(g.ours.map((r) => r.id), [late.id, held.id, undated.id]);
  assert.deepEqual(g.others.map((r) => r.id), [nobody.id]);
  assert.equal(pastWords(g.past), "1 done and 1 changed");
  assert.equal(pastWords([done]), "1 done");
});

test("the place is named, and an order nobody chose says so", () => {
  assert.equal(orderAndPlace(row()), "Consent order, page 1, para. 2");
  const bare = { version_id: null, page: null, paragraph: "", reader: null, missing: true, warning: null };
  assert.equal(orderAndPlace(row({ order: null, place: bare })), "Order not chosen");
});

const results: ResultOption[] = [
  { id: 7, application: { id: 1, title: "A" }, name: "Consent order", pronounced_on: null, order_family_id: 3, written: true, source_quality_label: "Entered order" },
  { id: 8, application: { id: 2, title: "B" }, name: "Order", pronounced_on: null, order_family_id: null, written: false, source_quality_label: "Clerk's note" },
];

test("a new requirement needs its place, unless the written order has not arrived", () => {
  const start = { ...draftOf(null, results, 1), text: "Pay", due: { basis: "none" as const, due: "", from: "", note: "", starts: "" } };
  assert.equal(start.result, 7);
  assert.match(problemOf(start, results, false)!, /page or paragraph/);
  assert.equal(problemOf({ ...start, version: 9, page: "2" }, results, false), null);
  assert.equal(problemOf({ ...start, result: 8 }, results, false), null);
  assert.match(problemOf({ ...start, result: 8, page: "2" }, results, false)!, /Choose the order/);
  assert.match(problemOf({ ...start, result: 8, due: { ...start.due, basis: "" } }, results, false)!, /where the date comes from/);
});

test("a worked-out date is sent with its working, and other answers clear it", () => {
  const due = { basis: "worked_out" as const, due: "2026-12-18", from: "2026-11-27", note: " 21 days after service ", starts: "" };
  const d = { ...draftOf(null, results, 1), text: " Pay ", version: 9, page: "2", due, changes: 4, how: "extended", task: true };
  assert.equal(problemOf({ ...d, due: { ...due, from: "" } }, results, false), "Give the day you counted from.");
  const body = bodyOf(d, false);
  assert.deepEqual([body.exact_text, body.due_basis_note, body.due_counted_from], ["Pay", "21 days after service", "2026-11-27"]);
  assert.deepEqual([body.changes, body.make_task], [{ term_id: 4, status: "extended" }, true]);
  const none = bodyOf({ ...d, due: { ...due, basis: "none" } }, true);
  assert.deepEqual([none.due_date, none.due_counted_from, none.due_basis_note], [null, null, ""]);
  assert.ok(!("changes" in none) && !("make_task" in none));
});

test("editing an older entry with no answer about its date is allowed", () => {
  const old = draftOf(row({ due_date: "2026-12-11" }), results, null);
  assert.equal(problemOf(old, results, true), null);
  assert.equal(bodyOf(old, true).due_date, "2026-12-11");
  assert.equal(bodyOf(draftOf(row({ notes: "Ask the registry" }), results, null), true).notes, "Ask the registry");
});

test("a requirement already done keeps its own word when only the day or document changes", () => {
  assert.equal(doneStatus(row({ state: "done", status: "satisfied" })), "satisfied");
  assert.equal(doneStatus(row({ status: "breach_alleged" })), "complied");
});

test("an order made without an application names itself and opens by itself", () => {
  const url = (app?: number) => `/applications${app ? `/${app}` : ""}`;
  const alone = row({ application: null, order: null, order_name: "Case plan order",
    place: { version_id: null, page: null, paragraph: "", reader: null, missing: true, warning: null } });
  assert.equal(orderAndPlace(alone), "Case plan order");
  assert.equal(requirementPath(url, alone), `/applications?term=${alone.id}`);
  assert.equal(requirementPath(url, row({ id: 4 })), "/applications/1?term=4");
});

test("an order without an application needs its document, or a name until it arrives", () => {
  const start = { ...draftOf(null, [], null), text: "List the witnesses", due: { basis: "none" as const, due: "", from: "", note: "", starts: "" } };
  assert.equal(start.result, DIRECT); // nothing else is recorded to choose from
  assert.match(problemOf(start, [], false)!, /give its name/);
  assert.equal(problemOf({ ...start, name: "Case plan order" }, [], false), null);
  assert.match(problemOf({ ...start, version: 9 }, [], false)!, /page or paragraph/);
  assert.deepEqual(directOf({ ...start, name: " Case plan order ", source: "clerk_note" }),
    { pronounced_on: null, order_name: "Case plan order", source_quality: "clerk_note" });
  assert.deepEqual(directOf({ ...start, version: 9, name: "Typed first", made: "2026-11-02" }), { pronounced_on: "2026-11-02", order_name: "" });
});

const suggested = (over: Partial<OrderSuggestion["payload"]> = {}): OrderSuggestion => ({
  id: 4, title: "Name everyone told to stop work", accept_blocked: "", citations: [], payload: {
    source_uuid: "u", page: 3, paragraph: "7", words: "Northgate shall name them.", due_date: "", due_basis: "none", starts: "", party_name: "Northgate",
    order: "Order for particulars", goes_under: "Particulars", still_to_choose: [], order_id: 9, party_id: 6, result_id: 7, ...over } });

test("what AI found says where, who and when, and never guesses", () => {
  assert.equal(suggestionPlace(suggested()), "Order for particulars, page 3, para. 7");
  assert.equal(suggestionPlace(suggested({ paragraph: "" })), "Order for particulars, page 3");
  assert.equal(suggestionDate(suggested()), "The order gives no date.");
  assert.equal(suggestionDate(suggested({ due_basis: "court", due_date: "2027-01-08" })), "Due 8 Jan 2027, as written in the order.");
  assert.equal(suggestionDate(suggested({ due_basis: "court", due_date: "2027-01-08", read_from: "A scan." })), "Due 8 Jan 2027, as read from a scan.");
  assert.match(suggestionDate(suggested({ starts: "within 14 days of service" })), /no day, only: “within 14 days of service”/);
  assert.match(suggestionDate(suggested({ due_basis: "" })), /read yourself/);
  assert.match(suggestionWho(suggested({ party_name: "" })), /left empty/);
  assert.equal(suggestionMissing(suggested()), "");
  assert.equal(suggestionMissing(suggested({ still_to_choose: ["the date", "the result it belongs to"] })),
    "Choose the date and the result it belongs to before you accept.");
});

test("changing a suggestion before accepting keeps its words, page and order", () => {
  const s = suggested();
  const d = suggestionDraft(s);
  assert.equal(problemOf(d, [{ id: 7, written: true } as ResultOption], false), null);
  assert.equal(problemOf(suggestionDraft(suggested({ due_basis: "" })), [{ id: 7, written: true } as ResultOption], false), "Say where the date comes from.");
  assert.match(problemOf(suggestionDraft(suggested({ result_id: null })), [], false) ?? "", /result/);
  const sent = editedSuggestion(s, { ...d, text: "Something else", page: "9", summary: "", who: null, result: DIRECT,
    due: { ...d.due, basis: "court", due: "2027-02-01" } });
  assert.equal(sent.title, s.payload.words);
  assert.deepEqual([sent.payload.words, sent.payload.page, sent.payload.source_uuid], [s.payload.words, 3, "u"]);
  assert.deepEqual([sent.payload.party_id, sent.payload.result_id, sent.payload.due_date, sent.payload.due_basis], [null, 0, "2027-02-01", "court"]);
});
