import assert from "node:assert/strict";
import { test } from "node:test";
import type { ChronEvent } from "../chronology/types";
import { passageEvents } from "./passageEvents.ts";

test("related events are backed by a visible account or reviewed relationship citing the selected passage", () => {
  const event = (id: number, fields: Partial<ChronEvent> = {}) =>
    ({ id, cases: ["C1"], accounts: [], relations: [], ...fields }) as ChronEvent;
  const account = (anchorId: number, visibleIn = ["C1"]) =>
    ({ source: { anchor_id: anchorId }, visible_in: visibleIn }) as ChronEvent["accounts"][number];
  const relation = (anchorId: number, reviewStatus: "reviewed" | "proposed", visibleIn = ["C1"]) =>
    ({ sources: [{ anchor_id: anchorId }], review_status: reviewStatus, visible_in: visibleIn }) as ChronEvent["relations"][number];

  const candidates = [
    event(1, { accounts: [account(22)] }),
    event(2, { relations: [relation(23, "reviewed")] }),
    event(3, { accounts: [account(99)] }),
    event(4, { accounts: [account(22, ["C2"])] }),
    event(5, { cases: ["C2"], accounts: [account(22, ["C2"])] }),
    event(6, { relations: [relation(22, "proposed")] }),
    event(7, { relations: [relation(22, "reviewed", ["C2"])] }),
    event(8),  // The chronology endpoint omits accounts and relations with revoked sources.
  ];
  assert.deepEqual(passageEvents(candidates, "C1", new Set([22, 23])).map(({ id }) => id), [1, 2]);
});
