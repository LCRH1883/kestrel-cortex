import { investigationUrl } from "./data";
import { entityUrl, relationshipUrl } from "./entityData";
import { originalUrl, readingSuffix } from "./evidenceData";
import { hypothesisUrl } from "./hypothesisData";
import { placeMapUrl } from "./placeData";
import { attributeUrl } from "./profileData";
import { findingUrl, reportUrl } from "./reportData";
import { timelineUrl } from "./timelineData";
import { workUrl } from "./workData";

export const resultKinds = {
  originals: "Original files", records: "Public records", citations: "Saved citations", research: "Research notes",
  references: "Evidence references", entities: "Entities", attributes: "Entity attributes", relationships: "Relationships",
  timeline: "Timeline events", places: "Map places", findings: "Findings", hypotheses: "Hypotheses",
  work: "Tasks & leads", flags: "Evidence flags", reports: "Saved reports",
};
export type ResultKind = keyof typeof resultKinds;
export type Result = {
  id: number; title: string; label: string; context: string; anchors?: number[]; numbers?: number[];
} & (
  { kind: "records"; original_id: number; row: number } |
  { kind: "flags" | "citations"; original_id: number; anchor_id: number | null } |
  { kind: "originals"; page?: number; visual_page?: number; transcript_line?: number } |
  { kind: "attributes"; entity_id: number } |
  { kind: Exclude<ResultKind, "records" | "flags" | "citations" | "originals" | "attributes"> }
);
export interface ResultGroup {
  kind: ResultKind; total: number; page: number; page_size: number; items: Result[]; unavailable: number;
}

export function resultUrl(id: number, row: Result): string {
  switch (row.kind) {
    case "originals": return originalUrl(id, row.id) + readingSuffix(row.page, row.visual_page, row.transcript_line);
    case "records": return originalUrl(id, row.original_id) + "&row=" + row.row;
    case "citations": return originalUrl(id, row.original_id, row.anchor_id ?? undefined);
    case "flags": return originalUrl(id, row.original_id, row.anchor_id ?? undefined) + "&flag=" + row.id;
    case "research": return investigationUrl(id, "research") + "?item=" + row.id;
    case "references": return investigationUrl(id, "evidence") + "?view=references&item=" + row.id;
    case "entities": return entityUrl(id, row.id);
    case "attributes": return attributeUrl(id, row.entity_id, row.id);
    case "relationships": return relationshipUrl(id, row.id);
    case "timeline": return timelineUrl(id, row.id);
    case "places": return placeMapUrl(id, row.id);
    case "findings": return findingUrl(id, row.id) + (row.anchors ? "&citations=" + row.anchors.join(",") : "");
    case "hypotheses": return hypothesisUrl(id, row.id);
    case "work": return workUrl(id, row.id);
    case "reports": return reportUrl(id, row.id) + (row.numbers ? "&sources=" + row.numbers.join(",") : "");
  }
}

export function searchUrl(id: number, q: string, kind = "", page = 1) {
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (kind) params.set("kind", kind);
  if (page > 1) params.set("page", String(page));
  return investigationUrl(id, "search") + (params.size ? "?" + params : "");
}
