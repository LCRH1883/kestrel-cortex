import type { Coordinate } from "@caseorg/ui/geo/geography";

export type Feature = {
  name: string;
  kind: "street" | "water" | "park" | "building" | "landmark" | "area" | "measurement";
  paths: Coordinate[][];
  closed: boolean;
};
export const maxLayerSize = 8 * 1024 * 1024;
export const layerFile = /\.(osm|geojson)$/i;

function point(position: unknown): Coordinate {
  if (Array.isArray(position)) {
    const [longitude, latitude] = position;
    if (typeof longitude === "number" && typeof latitude === "number" &&
        Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180) return { longitude, latitude };
  }
  throw Error("Expected longitude and latitude in degrees.");
}

const same = (a: Coordinate, b: Coordinate) => a.latitude === b.latitude && a.longitude === b.longitude;

export function parseLayer(filename: string, text: string) {
  const features: Feature[] = [];
  let vertices = 0;
  function add(type: string, coords: unknown, tags: Record<string, unknown>) {
    if (!Array.isArray(coords)) throw Error("Missing map coordinates.");
    const closed = type === "Polygon";
    const paths = type === "Point" ? [[point(coords)]] : type === "LineString" ? [coords.map(point)]
      : closed ? coords.map(ring => {
        if (!Array.isArray(ring)) throw Error("Invalid polygon ring.");
        return ring.map(point);
      }) : [];
    if (!paths.length) throw Error("Use points, lines or polygons in the map file.");
    for (const path of paths) {
      vertices += path.length;
      if (vertices > 100000 || features.length >= 10000) throw Error("Use a smaller region (10,000 features and 100,000 points maximum).");
      if (closed && (path.length < 4 || !same(path[0], path[path.length - 1]))) throw Error("Polygon rings must be closed.");
      if (type === "LineString" && path.length < 2) throw Error("Lines need at least two points.");
    }
    const name = typeof tags.name === "string" ? tags.name.trim().slice(0, 120) : "";
    const kind = type === "Point" ? "landmark" : tags.waterway || tags.natural === "water" || tags.kind === "water" ? "water"
      : closed ? tags.building || tags.kind === "building" ? "building"
        : tags.leisure === "park" || tags.kind === "park" ? "park" : "area"
      : tags.kind === "measurement" ? "measurement" : "street";
    features.push({ paths, name, kind, closed });
  }
  if (/\.osm$/i.test(filename)) readOsm(text, add);
  else {
    const data = JSON.parse(text);
    if (data?.type !== "FeatureCollection" || !Array.isArray(data.features)) throw Error("Choose a GeoJSON FeatureCollection.");
    for (const entry of data.features) {
      const geometry = entry?.geometry;
      if (entry?.type !== "Feature" || typeof geometry?.type !== "string") throw Error("Missing GeoJSON feature geometry.");
      const { type, coordinates } = geometry;
      if (["MultiPoint", "MultiLineString", "MultiPolygon"].includes(type) && Array.isArray(coordinates)) {
        for (const part of coordinates) add(type.slice(5), part, entry.properties ?? {});
      } else add(type, coordinates, entry.properties ?? {});
    }
  }
  if (!features.length) throw Error("No supported features found in this region.");
  return features;
}

function readOsm(text: string, add: (type: string, coords: unknown, tags: Record<string, string>) => void) {
  if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw Error("Use plain OSM XML without document types or entities.");
  const root = new DOMParser().parseFromString(text, "application/xml").documentElement;
  if (root.tagName !== "osm" || root.querySelector("parsererror")) throw Error("Invalid OpenStreetMap XML.");
  const nodes = new Map<string, number[]>();
  const tags = (element: Element) => Object.fromEntries(Array.from(element.querySelectorAll(":scope > tag"),
    t => [t.getAttribute("k") ?? "", t.getAttribute("v") ?? ""]));
  for (const node of root.querySelectorAll(":scope > node")) {
    const id = node.getAttribute("id");
    const lon = node.getAttribute("lon")?.trim(), lat = node.getAttribute("lat")?.trim();
    if (!id || nodes.has(id) || !lon || !lat) throw Error("Invalid OSM node.");
    const coords = [Number(lon), Number(lat)];
    if (nodes.size >= 100000) throw Error("Choose an extract with at most 100,000 nodes.");
    if (!(Math.abs(coords[0]) <= 180 && Math.abs(coords[1]) <= 90)) throw Error("Invalid OSM coordinates.");
    nodes.set(id, coords);
    const props = tags(node);
    if (props.name) add("Point", coords, props);
  }
  for (const way of root.querySelectorAll(":scope > way")) {
    const props = tags(way);
    if (!(props.highway || props.building || props.natural === "water" || props.waterway || props.leisure === "park")) continue;
    const coords = Array.from(way.querySelectorAll(":scope > nd"), nd => nodes.get(nd.getAttribute("ref") ?? ""));
    if (coords.includes(undefined)) throw Error("The OSM extract is missing referenced nodes.");
    if (props.highway || props.waterway) add("LineString", coords, props);
    else add("Polygon", [coords], props);
  }
}

export function distanceKm(points: Coordinate[], close = false) {
  const rad = Math.PI / 180;
  let sum = 0;
  for (let i = 1; i < points.length + Number(close && points.length > 2); i++) {
    const a = points[i - 1], b = points[i % points.length];
    const h = Math.sin((a.latitude - b.latitude) * rad / 2) ** 2 +
      Math.cos(a.latitude * rad) * Math.cos(b.latitude * rad) * Math.sin((a.longitude - b.longitude) * rad / 2) ** 2;
    sum += 12742.0176 * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  return sum;
}

export function lengthLabel(points: Coordinate[], close = false) {
  const km = distanceKm(points, close);
  return km < 1 ? Math.round(km * 1000) + " m" : km.toLocaleString(undefined, { maximumFractionDigits: 2 }) + " km";
}

export function drawing(name: string, points: Coordinate[], area: boolean) {
  const line = points.map(p => [p.longitude, p.latitude]);
  const geometry = area ? { type: "Polygon", coordinates: [[...line, line[0]]] } : { type: "LineString", coordinates: line };
  return JSON.stringify({ type: "FeatureCollection", features: [{ type: "Feature", geometry,
    properties: { name, kind: area ? "area" : "measurement", origin: "Analyst drawing" } }] });
}


// Ray casting on the displayed longitude/latitude chart. Unwrap along the ring so a small
// polygon straddling 180° does not also include the opposite side of the planet.
export function insideArea(point: Coordinate, ring: Coordinate[]) {
  if (ring.length < 3) return false;
  const delta = (degrees: number) => ((degrees + 540) % 360) - 180;
  let x = delta(ring[0].longitude - point.longitude), inside = false;
  for (let i = 0; i < ring.length; i++) {
    const a = ring[i], b = ring[(i + 1) % ring.length];
    const y = a.latitude - point.latitude, nextY = b.latitude - point.latitude;
    const nextX = x + delta(b.longitude - a.longitude);
    const cross = x * nextY - nextX * y;
    if (Math.abs(cross) < 1e-12 && x * nextX <= 1e-12 && y * nextY <= 1e-12) return true;
    if ((y > 0) !== (nextY > 0) && cross / (nextY - y) > 0) inside = !inside;
    x = nextX;
  }
  return inside;
}
