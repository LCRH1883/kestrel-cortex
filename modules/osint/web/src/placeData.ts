import { investigationUrl } from "./data";
import type { LinkCitation } from "./entityData";
import type { Confidence } from "./reportData";
import type { EventDates } from "./timelineDates";

export type PlacePrecision = "point" | "area" | "unknown";
export interface Place {
  id: number;
  title: string;
  precision: PlacePrecision;
  latitude: number | null;
  longitude: number | null;
  radius_km: number | null;
  confidence: Confidence;
  citation_count: number;
  entity_id: number | null;
  event_id: number | null;
}
export interface PlaceDetail extends Place {
  note: string;
  citations: LinkCitation[];
  entity: { id: number; label: string } | null;
  event: ({ id: number; title: string } & EventDates) | null;
}
export interface PlaceList { places: Place[]; total: number; page: number; page_size: number }
export interface PlaceOrigin { original?: number; anchor?: number; entity?: number; event?: number }

export const placesPath = (id: number) => `investigations/${id}/places`;
export const placesKey = (id: number) => ["investigations", id, "places"] as const;

export function placeMapUrl(id: number, placeId?: number, page?: number) {
  const params = new URLSearchParams({ view: "map" });
  if (placeId) params.set("place", String(placeId));
  if (page) params.set("page", String(page));
  return investigationUrl(id) + "?" + params;
}

/** Coordinates that came with the evidence. The analyst still reviews them before saving. */
export interface PlacePosition { latitude: number; longitude: number; note: string }

export function newPlaceUrl(id: number, origin: PlaceOrigin = {}, position?: PlacePosition) {
  const params = new URLSearchParams({ view: "map", new: "1" });
  for (const [key, value] of Object.entries(origin)) {
    if (value) params.set(key, String(value));
  }
  if (position) {
    params.set("latitude", String(position.latitude));
    params.set("longitude", String(position.longitude));
    params.set("note", position.note);
  }
  return investigationUrl(id) + "?" + params;
}

export function positionFrom(params: URLSearchParams): PlacePosition | undefined {
  const [latitude, longitude] = ["latitude", "longitude"].map(key => params.get(key) ? Number(params.get(key)) : NaN);
  if (!(Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180)) return undefined;
  return { latitude, longitude, note: (params.get("note") ?? "").slice(0, 2000) };
}

export function locationLabel(place: Place) {
  if (place.precision === "unknown" || place.latitude === null || place.longitude === null) return "Unresolved location";
  const point = `${place.latitude}°, ${place.longitude}°`;
  return place.precision === "area" ? `Approximate area · ${point} · ${place.radius_km} km radius` : `Point · ${point}`;
}
