import { api } from "@caseorg/api-client/http";
import { entitiesPath, entityUrl, type LinkCitation } from "./entityData";
import type { Confidence } from "./reportData";

export interface EntityAttribute {
  id: number; entity_id: number; entity_label: string; name: string; value: string;
  confidence: Confidence; note: string; multiple_values: boolean; citations: LinkCitation[];
  revision: number; updated_at: string;
}

interface AttributeList {
  attributes: EntityAttribute[]; page: number; page_size: number; total: number;
}

export function attributeUrl(id: number, entityId: number, attributeId: number) {
  return `${entityUrl(id, entityId)}&attribute=${attributeId}`;
}

export function attributesPath(id: number, entityId: number) {
  return `${entitiesPath(id)}/${entityId}/attributes`;
}

export function loadAttributes(id: number, entityId: number, selected: number, page: number, signal: AbortSignal) {
  const query = selected ? `attribute_id=${selected}` : `page=${page}`;
  return api<AttributeList>(`${attributesPath(id, entityId)}?${query}`, { signal });
}
