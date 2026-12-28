import assert from "node:assert/strict";
import { test } from "node:test";
import { eventTab, filedPleadings, filedTitle, kindCounts } from "./courtEvents.ts";

const event = (id: number, event_kind: string, event_date: string | null, family_class: number | null = 1) =>
  ({ id, event_kind, event_date, family_class });

test("a kind with no tab of its own shows under All events", () => {
  assert.equal(eventTab("heard"), "heard");
  assert.equal(eventTab("sworn"), "");
  assert.equal(eventTab(""), "");
});

test("counts events by kind", () => {
  const counts = kindCounts([event(1, "filed", null), event(2, "filed", null), event(3, "served", null)]);
  assert.equal(counts.get("filed"), 2);
  assert.equal(counts.get("heard"), undefined);
});

test("the strip shows the last pleadings filed, oldest first, and nothing dated ahead", () => {
  const events = [
    event(4, "filed", "2025-07-12"), event(1, "filed", "2025-03-14"), event(2, "filed", "2025-04-04"),
    event(3, "filed", "2025-05-01", 2), event(5, "filed", null), event(6, "filed", "2030-01-01"),
    event(7, "served", "2025-03-21"), event(8, "filed", "2024-01-01"),
  ];
  assert.deepEqual(filedPleadings(events, "2026-12-25"), [1, 2, 4]);
});

test("a filed pleading's title does not repeat Filed", () => {
  assert.equal(filedTitle("Filed Notice of civil claim"), "Notice of civil claim");
  assert.equal(filedTitle("Filed: response"), "Response");
  assert.equal(filedTitle("Amended claim filed"), "Amended claim filed");
  assert.equal(filedTitle("Filed"), "Filed");
});
