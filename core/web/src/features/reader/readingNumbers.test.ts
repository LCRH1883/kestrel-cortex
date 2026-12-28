import assert from "node:assert/strict";
import test from "node:test";
import { groupedRetries, rememberRetry } from "./scanLineEdit.ts";
import { readingGaps, readingNegations, readingNumbers, type Reading } from "./readingNumbers.ts";

function storedNumberGaps(stored: Reading, proposed: Reading, edits: Record<number, string>) {
  return readingGaps(stored, proposed, edits).numbers;
}

function storedNegationGaps(stored: Reading, proposed: Reading, edits: Record<number, string>) {
  return readingGaps(stored, proposed, edits).negatives;
}

function line(start: number, end: number, y = 0) {
  const polygon: [number, number][] = [[0, y], [1, y], [1, y + .1], [0, y + .1]];
  return { start, end, polygon };
}
function retry(text: string) {
  return { 0: [{ text, source: "English + Korean" }] };
}

const empty = { text: "" };
function page(text: string) {
  return { text, lines: [line(0, Array.from(text).length)] };
}

test("removing the only amount or adding a number is visible", () => {
  assert.deepEqual(readingNumbers(empty, page("Paid CAD 001.20"), { 0: "Paid" }, {}), [
    { index: 0, current: "", differences: [{ source: "Before edit", value: "CAD 001.20" }] },
  ]);
  assert.equal(readingNumbers(empty, page("Paid"), { 0: "Paid 0" }, {})[0].current, "0");
});

test("financial signs, dates, currency, paragraph numbers and duplicate values remain distinct", () => {
  for (const [first, second] of [
    ["CAD 1,250.00", "USD 1,250.00"], ["− 75 %", "75 %"], ["( 50 )", "50"],
    ["May 8, 2024", "March 8, 2024"], ["2026년 1월 3일", "2026년 3월 1일"],
    ["6- 7.", "6. 7."], ["INV-014", "INV-14"], ["100 100", "100"],
  ]) assert.equal(readingNumbers(empty, page(first), {}, retry(second)).length, 1, first);
  assert.deepEqual(readingNumbers(empty, page("Paid CAD 125"), { 0: "Received  CAD   125" }, {}), []);
});

test("only uniquely positioned stored lines are compared, even with a new heading", () => {
  const stored = page("대금 105");
  const proposed = { text: "𠀀\n대금 150", lines: [line(0, 1, .4), line(2, 8)] };
  assert.deepEqual(readingNumbers(stored, proposed, {}, {}), [
    { index: 1, current: "150", differences: [{ source: "Stored", value: "105" }] },
  ]);
  assert.deepEqual(readingNumbers({ ...stored, lines: [...stored.lines, ...stored.lines] }, proposed, {}, {}), []);
  assert.deepEqual(readingNumbers(stored, { ...proposed, lines: [line(0, 1), line(2, 8)] }, {}, {}), []);
});

test("retained corrections, failed rereads and identical alternatives have separate handling", () => {
  const proposed = { text: "125", lines: [{ ...line(0, 3), reviewed_from: "12.5", original: "12.5" }] };
  assert.deepEqual(readingNumbers(empty, proposed, {}, retry(""))[0].differences, [
    { source: "Initial OCR", value: "12.5" }, { source: "English + Korean", value: "" },
  ]);
  assert.deepEqual(readingNumbers(empty, page("125"), {}, {}), []);
});

test("a missing row is found even when another row repeats the same amount", () => {
  const stored = { text: "CAD 50\nCAD 50", lines: [line(0, 6), line(7, 13, .5)] };
  assert.deepEqual(storedNumberGaps(stored, page("CAD 50"), {}), [
    { start: 7, value: "CAD 50", box: [0, .5, 1, .6] },
  ]);
  assert.equal(storedNumberGaps(stored, { text: "", lines: [] }, {}).length, 2);
  assert.deepEqual(storedNumberGaps(stored, stored, { 0: "No amount" }), []);
});

test("reflow, nearby boxes and duplicate amounts are checked by occurrence", () => {
  const stored = page("100 100");
  const split = { text: "100\n100", lines: [line(0, 3, .01), line(4, 7, .02)] };
  assert.deepEqual(storedNumberGaps(stored, split, {}), []);
  assert.deepEqual(storedNumberGaps(split, stored, {}), []);
  assert.equal(storedNumberGaps(stored, split, { 0: "101" }).length, 1);
  assert.equal(storedNumberGaps(stored, { text: "100", lines: [line(0, 3, .01)] }, {}).length, 1);
});

test("ordinary PDF word boxes use code-point offsets and exclude whole-page transcripts", () => {
  const stored: Reading = { text: "𠀀 6. 7.\nTotal 125",
    words: [[2, 4, 0, 0, .2, .1], [5, 7, .3, 0, .5, .1], [14, 17, .4, .5, .9, .6]] };
  const proposed = page("6. 7.");
  assert.deepEqual(storedNumberGaps(stored, proposed, {}), [
    { start: 14, value: "125", box: [.4, .5, .9, .6] },
  ]);
  assert.deepEqual(storedNumberGaps({ ...stored, page_level: true }, proposed, {}), []);
});

test("an amount in the right column cannot hide one missing on the left", () => {
  const stored: Reading = { text: "50 50", words: [[0, 2, 0, 0, .1, .1], [3, 5, .8, 0, .9, .1]] };
  const proposed: Reading = { text: "50", lines: [
    { start: 0, end: 2, polygon: [[.8, 0], [.9, 0], [.9, .1], [.8, .1]] },
  ] };
  assert.deepEqual(storedNumberGaps(stored, proposed, {}), [{ start: 0, value: "50", box: [0, 0, .1, .1] }]);
  assert.deepEqual(storedNumberGaps(stored, { text: "", lines: [] }, {}),
    [{ start: 0, value: "50 50", box: [0, 0, .9, .1] }]);
});

test("wording alerts include moved or removed negatives and ignore curly apostrophe changes", () => {
  for (const [first, second] of [
    ["I did not approve or sign.", "I did approve or not sign."],
    ["We cannot send payment.", "We can send payment."],
    ["대금을 받지 않았다.", "대금을 받았다."],
    ["그는 서명 안 했다.", "그는 서명 했다."],
    ["There was no payment.", "There was payment."],
  ]) {
    assert.equal(readingNegations(empty, page(first), {}, retry(second)).length, 1);
    assert.equal(readingNegations(empty, page(first), { 0: second }, {}).length, 1);
  }
  assert.deepEqual(readingNegations(empty, page("I didn’t pay."), {}, retry("I DIDN'T pay!")), []);
  assert.deepEqual(readingNegations(empty, page("안녕하세요"), {}, retry("notable notice")), []);
});

test("handwriting alternatives are compared without modifying proposed text", () => {
  const proposed = { ...page("Paid CAD 125"), alternatives: { 0: "Not paid CAD 150" } };
  assert.equal(readingNegations(empty, proposed, {}, {})[0].differences[0].source, "Handwriting alternative");
  assert.equal(readingNumbers(empty, proposed, {}, {})[0].differences[0].value, "CAD 150");
  assert.equal(proposed.text, "Paid CAD 125");
  assert.deepEqual(readingNegations(page("No payment"), page("Payment"), {}, {})[0].current, "");
});

test("missing English and Korean negative lines retain the original scan location", () => {
  const stored = { text: "Not paid\n못 받았다\nNot paid", lines: [line(0, 8), line(9, 14, .4), line(15, 23, .7)] };
  const remaining = { text: "Not paid", lines: [line(0, 8, .7)] };
  const gaps = storedNegationGaps(stored, remaining, {});
  assert.deepEqual(gaps, [{ start: 0, value: "not", box: [0, 0, 1, .1] },
    { start: 9, value: "못", box: [0, .4, 1, .5] }]);
  assert.deepEqual(storedNegationGaps(stored, stored, { 0: "Paid" }), []); // already paired
  assert.deepEqual(storedNegationGaps({ ...stored, page_level: true }, remaining, {}), []);
});

test("negative checks tolerate line splits and punctuation but count repeated words", () => {
  const stored = page("Didn't pay. Never paid.");
  const split = { text: "DIDN’T pay\nnever paid", lines: [line(0, 10, .01), line(11, 21, .02)] };
  assert.deepEqual(storedNegationGaps(stored, split, {}), []);
  assert.deepEqual(storedNegationGaps(split, stored, {}), []);
  assert.equal(storedNegationGaps(stored, split, { 1: "paid" })[0].value, "never");
  assert.equal(storedNegationGaps(page("not now, not ever"), split, { 0: "not now", 1: "ever" })[0].value, "not");
});

test("a repeated negative in another column cannot hide the missing word", () => {
  const stored: Reading = { text: "𠀀 not not", words: [[2, 5, 0, 0, .1, .1], [6, 9, .8, 0, .9, .1]] };
  const proposed: Reading = { text: "NOT", lines: [
    { start: 0, end: 3, polygon: [[.8, 0], [.9, 0], [.9, .1], [.8, .1]] },
  ] };
  assert.deepEqual(storedNegationGaps(stored, proposed, {}), [{ start: 2, value: "not", box: [0, 0, .1, .1] }]);
  assert.deepEqual(storedNegationGaps(page("안녕하세요 notable"), { text: "", lines: [] }, {}), []);
});

function shifted(text: string) {
  return { text, lines: [line(0, Array.from(text).length, .001)] };
}

test("small scan shifts still reveal new negatives and changed currency, signs and dates", () => {
  const stored = page("Paid CAD 50");
  const proposed = shifted("Not paid USD 50");
  assert.deepEqual(readingNumbers(stored, proposed, {}, {}), [
    { index: 0, current: "USD 50", differences: [{ source: "Stored nearby", value: "CAD 50" }] },
  ]);
  assert.equal(readingNegations(stored, proposed, {}, {})[0].current, "“not” (word 1)");
  for (const [a, b] of [["− 75", "75"], ["May 5", "June 5"], ["10 20", "20 10"]]) {
    assert.equal(readingNumbers(page(a), shifted(b), {}, {}).length, 1);
  }
  assert.deepEqual(readingNumbers(stored, shifted(stored.text), {}, {}), []);
});

test("nearby lines warn once, and edits still compare against the initial reading", () => {
  const stored = page("안 받았다 125");
  const proposed = shifted("받았다 150");
  assert.equal(readingNegations(stored, proposed, {}, {})[0].differences[0].value, "“안” (word 1)");
  assert.deepEqual(storedNumberGaps(stored, proposed, {}), []);
  assert.deepEqual(storedNegationGaps(stored, proposed, {}), []);
  assert.deepEqual(readingNumbers(stored, proposed, { 0: stored.text }, {})[0].differences,
    [{ source: "Before edit", value: "150" }]);
});

test("ambiguous, merged or split lines cannot claim a nearby match in either direction", () => {
  const one = page("CAD 50");
  const two = { text: "USD 50\n75", lines: [line(0, 6, .001), line(7, 9, .002)] };
  for (const extra of [line(7, 9, .002), line(7, 9, .001),
    { ...line(7, 9), polygon: [[.9, 0], [1, 0], [1, .1], [.9, .1]] as [number, number][] }]) {
    const many = { ...two, lines: [two.lines[0], extra] };
    assert.deepEqual(readingNumbers(one, many, {}, {}), []);
    assert.deepEqual(readingNumbers(many, one, {}, {}), []);
  }
  assert.deepEqual(readingNumbers(one, { text: "75", lines: [line(0, 2, .2)] }, {}, {}), []);
});

test("time, duration, currency and scale stay visible when digits are unchanged", () => {
  for (const [first, second] of [
    ["Delivery by 9 a.m. today.", "Delivery by 9 p.m. today."],
    ["We agreed on 2 million dollars.", "We agreed on 2 billion dollars."],
    ["Pay within 30 days.", "Pay within 30 months."],
    ["The amount was 500 dollars.", "The amount was 500 euros."],
    ["The fee was 10 percent.", "The fee was 10 dollars."],
    ["회의는 오전 9 시입니다.", "회의는 오후 9 시입니다."],
    ["총 지급액은 5 만 원입니다.", "총 지급액은 5 억 원입니다."],
    ["2 days", "2 months"],
    ["10 AM", "10 PM"],
    ["계약 기간은 3 개월입니다.", "계약 기간은 3 년입니다."],
    ["Amount due 5 만원", "Amount due 5 억원"],
  ]) {
    const [change] = readingNumbers(page(first), page(second), {}, {});
    assert.ok(change, first);
    assert.notEqual(change.current, change.differences[0].value);
  }
  assert.deepEqual(readingNumbers(page("I am coming today."), page("I was coming today."), {}, {}), []);
});

function fragments(left: string, right: string, x = .5): Reading {
  const n = Array.from(left).length;
  return { text: left + "\n" + right, lines: [
    { start: 0, end: n, polygon: [[0, 0], [.46, 0], [.46, .1], [0, .1]] },
    { start: n + 1, end: n + 1 + Array.from(right).length, polygon: [[x, 0], [1, 0], [1, .1], [x, .1]] },
  ] };
}

test("split or merged amounts retain currency, sign, scale, time and duration", () => {
  for (const [left, right, changed] of [
    ["CAD", "50", "USD 50"], ["−", "75", "75"], ["30", "days", "30 months"],
    ["오전", "9시", "오후 9시"], ["5", "억 원", "5 만 원"], ["2", "million dollars", "2 billion dollars"],
  ]) {
    const original = left + " " + right;
    const split = fragments(left, right);
    assert.deepEqual(storedNumberGaps(page(original), split, {}), []);
    assert.deepEqual(storedNumberGaps(split, page(original), {}), []);
    assert.equal(storedNumberGaps(split, page(changed), {})[0]?.value, original);
    assert.equal(storedNumberGaps(page(changed), split, {})[0]?.value, changed);
  }
});

test("an edited stand-alone unit is checked against the stored PDF word boxes", () => {
  const stored: Reading = { text: "𠀀 30 days", words: [[2, 4, 0, 0, .46, .1], [5, 9, .5, 0, 1, .1]] };
  const next = fragments("30", "months");
  assert.deepEqual(storedNumberGaps(stored, next, {}), [{ start: 2, value: "30 days", box: [0, 0, 1, .1] }]);
  assert.deepEqual(storedNumberGaps(stored, next, { 1: "days" }), []);
  assert.deepEqual(storedNumberGaps(fragments("30", "days", .8), page("30"), {}), []);
});

test("swapping units between equal amounts cannot hide a change", () => {
  assert.equal(storedNumberGaps(page("CAD 50 and USD 50"), fragments("USD 50 and", "CAD 50"), {}).length, 1);
});

test("a separately boxed unit can change even when both positions match exactly", () => {
  const stored = fragments("30", "days");
  const proposed = fragments("30", "months");
  assert.equal(storedNumberGaps(stored, proposed, {})[0]?.value, "30 days");
  assert.deepEqual(storedNumberGaps(stored, proposed, { 1: "days" }), []);
  assert.equal(storedNumberGaps(stored, stored, { 1: "" })[0]?.value, "30 days");
  // Changing the digits is already reported by the direct comparison.
  assert.deepEqual(storedNumberGaps(stored, stored, { 0: "40" }), []);
});

test("a new line groups unmatched amounts and negatives at its actual edit index", () => {
  const proposed = { text: "Paid\nNot paid USD 100", lines: [line(0, 4), line(5, 21, .5)] };
  assert.deepEqual(readingGaps(page("Paid"), proposed, {}).proposedOnly,
    [{ index: 1, labels: ["not", "USD 100"] }]);
  assert.deepEqual(readingGaps(page("Paid"), proposed, { 1: "Paid" }).proposedOnly, []);
  assert.deepEqual(readingGaps(page("Paid"), proposed, { 1: "대금 50 원을 못 받았다" }).proposedOnly,
    [{ index: 1, labels: ["못", "50 원을"] }]);
});

test("a repeated amount is counted once per occurrence and keeps the number's line", () => {
  const split = fragments("CAD", "50");
  assert.deepEqual(readingGaps(page("Paid"), split, {}).proposedOnly, [{ index: 1, labels: ["CAD 50"] }]);
  assert.deepEqual(readingGaps(page("CAD 50"), split, {}).proposedOnly, []);
  assert.deepEqual(readingGaps(split, page("CAD 50"), {}).proposedOnly, []);
  assert.deepEqual(readingGaps(page("50"), fragments("50", "50"), {}).proposedOnly,
    [{ index: 1, labels: ["50"] }]);
});

test("first scans, plain transcripts and direct comparisons do not generate extra warnings", () => {
  const next = page("Not paid 125");
  for (const old of [empty, { text: "Paid" }, { ...page("Paid"), page_level: true }, page("Paid"), shifted("Paid")]) {
    assert.deepEqual(readingGaps(old, next, {}).proposedOnly, []);
  }
});

test("another language matching the draft cannot erase earlier amount or wording conflicts", () => {
  const proposed = page("Paid CAD 50");
  const first = rememberRetry({}, 0, { language: "ko", text: "50 원을 못 받았다" });
  const second = rememberRetry(first, 0, { language: "en", text: proposed.text });
  const all = groupedRetries(rememberRetry(second, 0, { text: "Paid USD 50" }));
  assert.deepEqual(readingNumbers(empty, proposed, {}, all)[0].differences, [
    { source: "English + Korean", value: "USD 50" }, { source: "Korean only", value: "50 원을" },
  ]);
  assert.deepEqual(readingNegations(empty, proposed, {}, all)[0].differences,
    [{ source: "Korean only", value: "“못” (word 3)" }]);
  assert.deepEqual(first, { 0: { ko: "50 원을 못 받았다" } });
});

test("identical suggestions share a choice until one language is read again", () => {
  const pair = rememberRetry(rememberRetry({}, 2, { text: "50" }), 2, { language: "en", text: "50" });
  assert.deepEqual(groupedRetries(pair)[2], [{ source: "English + Korean / English only", text: "50" }]);
  const otherLine = rememberRetry(pair, 0, { language: "ko", text: "대금" });
  const refreshed = groupedRetries(rememberRetry(otherLine, 2, { language: "en", text: "51" }));
  assert.deepEqual(refreshed[2], [{ source: "English + Korean", text: "50" }, { source: "English only", text: "51" }]);
  assert.deepEqual(refreshed[0], [{ source: "Korean only", text: "대금" }]);
});

test("unusable retries preserve the last usable reading and its amount and negative warnings", () => {
  const proposed = page("Paid CAD 50");
  const first = rememberRetry({}, 0, { language: "en", text: "Not paid USD 100" });
  for (const text of ["", "   ", "Paid\n100", "A".repeat(1001), "100\u0000"]) {
    const next = rememberRetry(first, 0, { language: "en", text });
    assert.equal(next, first);
    assert.deepEqual(rememberRetry({}, 0, { text }), {});
    const all = groupedRetries(next);
    assert.equal(readingNumbers(empty, proposed, {}, all)[0].differences[0].value, "USD 100");
    assert.equal(readingNegations(empty, proposed, {}, all)[0].differences[0].value, "“not” (word 1)");
  }
});
