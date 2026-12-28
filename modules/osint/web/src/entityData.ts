import { api } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";
import type { Confidence } from "./reportData";

export type EntityKind = "person" | "organization" | "place" | "document" | "event" | "other";
export const kindNames: Record<EntityKind, string> = {
  person: "Person", organization: "Organization", place: "Place", document: "Document", event: "Event", other: "Other",
};
export interface SourceCitation {
  id: number; original_id: number; filename: string; version: number; locator: string; quote: string;
}
export interface Entity {
  id: number; resolved_id: number; kind: EntityKind; label: string; aliases: string[]; namespace: string;
  identifier: string; citations: SourceCitation[];
}
export interface EntityList { entities: Entity[]; total: number; page: number; page_size: number }
export interface Candidate { entity: Entity; reasons: string[]; identifier_conflict: boolean }
export interface Decision {
  effective: boolean; id: number; left_id: number; right_id: number; decision: "accept" | "reject"; reason: string; created_at: string; undone_at: string | null;
}
export interface EntityDetail { entity: Entity; members: Entity[]; candidates: Candidate[]; decisions: Decision[] }
export interface Endpoint { id: number; label: string; resolved_id: number; resolved_label: string }
export interface LinkCitation extends Omit<SourceCitation, "id"> { anchor_id: number; sha256: string; title: string; kind: string }
export interface Relationship {
  id: number; source: Endpoint; target: Endpoint; kind: string; confidence: Confidence;
  note: string; within_same_entity: boolean; citations: LinkCitation[];
}
export interface RelationshipList { relationships: Relationship[]; page: number; page_size: number; total: number }
export const entitiesPath = (id: number) => `investigations/${id}/entities`;
export const relationshipsPath = (id: number) => `investigations/${id}/relationships`;
export const entitiesUrl = (id: number) => `${investigationUrl(id)}?view=entities`;
export const relationshipsUrl = (id: number) => `${investigationUrl(id)}?view=relationships`;
export const entityUrl = (id: number, entityId: number) => `${entitiesUrl(id)}&entity=${entityId}`;
export const relationshipUrl = (id: number, linkId: number) => `${relationshipsUrl(id)}&relationship=${linkId}`;
export const newEntityUrl = (id: number, original: number, anchor: number) =>
  `${entitiesUrl(id)}&new=1&original=${original}&anchor=${anchor}`;
export const newRecordEntityUrl = (id: number, dataset: number, row: number) =>
  `${entitiesUrl(id)}&new=1&dataset=${dataset}&row=${row}`;
export const newRelationshipUrl = (id: number, original: number, anchor: number) =>
  `${relationshipsUrl(id)}&new=1&original=${original}&anchor=${anchor}`;
export const entityLabel = (entity: Entity) =>
  [entity.label, kindNames[entity.kind], entity.identifier && `${entity.namespace} ${entity.identifier}`, `#${entity.id}`].filter(Boolean).join(" · ");
export function loadEntities(id: number, q: string, page: number, signal?: AbortSignal) {
  const search = new URLSearchParams({ q, page: String(page), page_size: "25" });
  return api<EntityList>(`${entitiesPath(id)}?${search}`, { signal });
}
