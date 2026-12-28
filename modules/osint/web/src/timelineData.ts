import { investigationUrl } from "./data";
import type { LinkCitation } from "./entityData";
import type { Confidence } from "./reportData";
import type { EventDates } from "./timelineDates";

export interface TimelineEntry extends EventDates {
  id: number; title: string; confidence: Confidence; citation_count: number; relationship_id: number | null;
}
export interface TimelineDetail extends TimelineEntry { note: string; citations: LinkCitation[] }
export interface TimelineList { events: TimelineEntry[]; total: number; page: number; page_size: number }
export interface TimelineDraftOrigin { original?: number; anchor?: number; relationship?: number; dataset?: number; row?: number }
export const timelinePath = (id: number) => `investigations/${id}/timeline`;
export const timelineKey = (id: number) => ["investigations", id, "timeline"] as const;
export function timelineUrl(id: number, eventId?: number, page?: number) {
  const params = new URLSearchParams({ view: "timeline" });
  if (eventId) params.set("event", String(eventId));
  if (page) params.set("page", String(page));
  return investigationUrl(id) + "?" + params;
}
export function newTimelineUrl(id: number, origin: TimelineDraftOrigin = {}) {
  const params = new URLSearchParams({ view: "timeline", new: "1" });
  Object.entries(origin).forEach(([key, value]) => { if (value) params.set(key, String(value)); });
  return investigationUrl(id) + "?" + params;
}
