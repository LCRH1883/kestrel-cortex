import assert from "node:assert/strict";
import test from "node:test";
import type { TimelineItem, TimelineResponse } from "./api";
import { graphDates, splitResponse } from "./adapter.ts";

const item = (id: string, type: string, start: string | null) =>
  ({ id, type, start, precision: start ? "day" : "unknown" }) as unknown as TimelineItem;

test("the date graph counts events outside the window too, so a narrowed filter can be widened again", () => {
  const data = {
    items: [item("event:2", "event", "2024-05-03"), item("account:9", "account", "2024-05-04")],
    context: {
      earlier: [item("event:1", "event", "2024-03-11")],
      later: [item("event:3", "event", "2024-06-02"), item("account:8", "account", "2024-09-02")],
      undated: [item("event:4", "event", null)],
    },
  } as unknown as TimelineResponse;
  assert.deepEqual(graphDates(splitResponse(data)), ["2024-03-11", "2024-05-03", "2024-06-02"]);
});
