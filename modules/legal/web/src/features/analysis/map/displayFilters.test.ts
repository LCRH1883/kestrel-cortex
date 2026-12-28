import assert from "node:assert/strict";
import test from "node:test";
import type { GraphEdge, GraphNode } from "../api";
import { displayGraph, groupedRecords } from "./displayFilters.ts";

const node = (id: string, kind: GraphNode["kind"], fields: Partial<GraphNode> = {}): GraphNode => ({
  id, kind, label: id, cases: ["A"], review_status: null, dispute_state: null, href: null, ...fields,
});
const edge = (source: string, target: string): GraphEdge => ({
  id: `${source}-${target}`, source, target, kind: "PARTICIPATED_IN", family: "participation",
  label: "", cases: ["A"], review_status: null, dispute_state: null,
});

test("party filtering keeps its eligible neighbours and excludes dangling edges", () => {
  const party = node("party:1", "party", { party_sides: ["ours"] });
  const event = node("event:1", "event");
  const other = node("event:2", "event");
  const source = node("anchor:1", "anchor");
  const direct = edge(party.id, event.id);
  assert.deepEqual(displayGraph([party, event, other, source], [direct, edge(event.id, source.id)], { party: party.id }),
    { nodes: [party, event], edges: [direct] });
  assert.deepEqual(displayGraph([party, event, other, source], [direct], { side: "ours" }).nodes, [party, event]);
  assert.deepEqual(displayGraph([party, event, other, source], [direct], { side: "opposing" }).nodes, []);
});

test("date filtering respects month precision and keeps undated sources as context", () => {
  const event = node("event:1", "event", { date_start: "2024-02-01", date_precision: "month" });
  const undated = node("event:2", "event");
  const source = node("anchor:1", "anchor", { evidence_type: "application/pdf" });
  assert.deepEqual(displayGraph([event, undated, source], [], { dateFrom: "2024-02-29" }).nodes, [event, source]);
  assert.deepEqual(displayGraph([event, undated, source], [], { dateFrom: "2024-03-01", evidenceType: "text/plain" }).nodes, []);
});

test("grouping labels a shared event once using all visible incident memberships", () => {
  const event = node("event:1", "event");
  const first = node("incident:1", "incident", { label: "First" });
  const second = node("incident:2", "incident", { label: "Second" });
  const groups = new Map(groupedRecords([event, first, second], [
    edge(event.id, second.id), edge(event.id, first.id),
  ], "incident"));
  assert.deepEqual(groups.get("First · Second"), [event]);
  assert.deepEqual(groups.get("First"), [first]);
});
