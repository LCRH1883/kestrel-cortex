import { investigationUrl } from "./data";
import { entityUrl, relationshipUrl } from "./entityData";
import { originalUrl } from "./evidenceData";
import { placeMapUrl } from "./placeData";
import { timelineUrl } from "./timelineData";

export const exportKinds = {
  entities: "Entities", relationships: "Relationships", events: "Timeline events", places: "Map places",
};
export type ExportKind = keyof typeof exportKinds;
export const maxCsvRecords = 80;

export const exportUrl = (id: number, kind?: ExportKind) =>
  investigationUrl(id) + "?view=export" + (kind ? "&kind=" + kind : "");
export const csvPath = (id: number) => `investigations/${id}/exports/csv`;
export const recordLinks = { entities: entityUrl, relationships: relationshipUrl, events: timelineUrl, places: placeMapUrl };

export interface CsvOption {
  id: number; title: string; label: string; confidence: string | null; citations: number;
  blocked: { id: number; filename: string; version: number }[];
}
export interface CsvOptions { items: CsvOption[]; page: number; page_size: number; total: number }

export interface CsvPreview {
  ids: number[]; kind: ExportKind; original_count: number; columns: string[]; rows: string[][];
  preview_token: string; download_url: string;
}

export function columnLink(id: number, preview: CsvPreview, row: string[], column: string) {
  const value = (name: string) => row[preview.columns.indexOf(name)];
  const pk = Number(value(column));
  if (column === "filename" || column === "locator" || column === "original_id" || column === "anchor_id") {
    return originalUrl(id, Number(value("original_id")), Number(value("anchor_id")));
  }
  if (!pk) return;
  if (column === "entity_id" || column === "source_id" || column === "target_id") return entityUrl(id, pk);
  if (column === "event_id") return timelineUrl(id, pk);
  if (column === "relationship_id") return relationshipUrl(id, pk);
  if (column === "place_id") return placeMapUrl(id, pk);
  if (column === "cited_record_id") {
    const role = value("citation_role");
    if (role === "record") return recordLinks[preview.kind](id, pk);
    if (role === "event") return timelineUrl(id, pk);
    if (role === "relationship") return relationshipUrl(id, pk);
    return entityUrl(id, pk);
  }
}
