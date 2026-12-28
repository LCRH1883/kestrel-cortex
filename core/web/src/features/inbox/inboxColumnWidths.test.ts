import assert from "node:assert/strict";
import { test } from "node:test";
import { compactUnder, fitInboxColumns, inboxColumnWidths, INBOX_SELECTION_WIDTH, MAX_WIDTH } from "./inboxColumnWidths.ts";

test("files preserve their own columns and width defaults", () => {
  const files = inboxColumnWidths(false, {});
  const mail = inboxColumnWidths(true, {});
  assert.deepEqual(Object.keys(files.widths), ["label", "subject", "kind", "status", "proceedings", "flags", "added"]);
  assert.equal(files.widths.label, 96);
  assert.equal(mail.widths.label, 100);
  assert.equal(files.widths.from, undefined);
  assert.equal(mail.widths.from, 174);
});

test("file widths clamp saved values and drive the horizontal scroll width", () => {
  const defaults = inboxColumnWidths(false, {});
  const resized = inboxColumnWidths(false, { subject: MAX_WIDTH + 1, flags: 0, from: 999, status: NaN });
  assert.equal(resized.widths.subject, MAX_WIDTH);
  assert.equal(resized.widths.flags, 40);
  assert.equal(resized.widths.status, defaults.widths.status);
  assert.equal(resized.widths.from, undefined);
  assert.equal(resized.scrollWidth, INBOX_SELECTION_WIDTH + Object.values(resized.widths).reduce((sum, width) => sum + width, 0));
  assert.equal(resized.scrollWidth - defaults.scrollWidth, MAX_WIDTH - 240 - 20);
});

test("less-used columns step aside, and the subject takes the room that is left", () => {
  const keys = ["label", "subject", "kind", "status", "proceedings", "flags", "added"] as const;
  const wide = fitInboxColumns(false, [...keys], {}, 1200);
  assert.deepEqual(wide.shown, [...keys]);
  assert.equal(wide.subject, 1200 - INBOX_SELECTION_WIDTH - (96 + 72 + 128 + 72 + 60 + 118));
  const narrow = fitInboxColumns(false, [...keys], {}, 530);
  assert.deepEqual(narrow.shown, ["label", "subject", "status", "proceedings"]);
  assert.equal(fitInboxColumns(false, [...keys], { subject: 300 }, 1200).subject, 300);
  assert.deepEqual(fitInboxColumns(true, ["from", "subject", "sent", "label"], {}, 480).shown, ["from", "subject", "sent"]);
  assert.deepEqual(fitInboxColumns(false, [...keys], {}, 0).shown, [...keys]);
});

test("the suggested case stays while other columns step aside", () => {
  const keys = ["from", "subject", "sent", "label", "kind", "suggested", "flags", "added"] as const;
  const wide = fitInboxColumns(true, [...keys], {}, 1200);
  assert.deepEqual(wide.shown, [...keys]);
  assert.deepEqual(fitInboxColumns(true, [...keys], {}, 775).shown, ["from", "subject", "sent", "suggested"]);
  const least = fitInboxColumns(true, [...keys], {}, compactUnder([...keys]));
  assert.deepEqual([least.shown, least.subject], [["from", "subject", "suggested"], 190], "narrower than this is one column");
  assert.equal(compactUnder(["from", "subject"]), 470);
  assert.equal(inboxColumnWidths(false, {}).widths.suggested, undefined);
});
