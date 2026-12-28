export type Coordinate = { latitude: number; longitude: number; radiusKm?: number | null };
export type MapPlace = Coordinate & { id: number; label: string; href: string };
export type Size = { width: number; height: number };
export type Camera = { latitude: number; longitude: number; zoom: number };
const radians = Math.PI / 180;
const earthRadiusKm = 6371.0088;
export const maxZoom = 131072;

export function wrapLongitude(lon: number) {
  return ((lon + 180) % 360 + 360) % 360 - 180;
}

function angularRadius(radiusKm = 0) {
  return Math.min(180, Math.max(0, radiusKm) / earthRadiusKm / radians);
}

export function mapScale(size: Size, zoom: number) {
  return Math.min(size.width / 360, size.height / 180) * zoom;
}

export function project(point: Coordinate, camera: Camera, size: Size) {
  const scale = mapScale(size, camera.zoom);
  return { x: size.width / 2 + wrapLongitude(point.longitude - camera.longitude) * scale,
    y: size.height / 2 - (point.latitude - camera.latitude) * scale };
}

// Fit the covered arcs, leaving the largest unoccupied longitude gap outside the view.
export function fitPlaces(places: Coordinate[], size: Size, limit = 12): Camera {
  if (!places.length) return { latitude: 0, longitude: 0, zoom: 1 };
  const arcs: [number, number][] = [];
  let south = 90, north = -90;
  for (const point of places) {
    const radius = angularRadius(point.radiusKm ?? 0);
    south = Math.min(south, Math.max(-90, point.latitude - radius));
    north = Math.max(north, Math.min(90, point.latitude + radius));
    const halfWidth = radius === 0 ? 0 : Math.abs(point.latitude) + radius >= 90 ? 180
      : Math.asin(Math.sin(radius * radians) / Math.cos(point.latitude * radians)) / radians;
    const start = wrapLongitude(point.longitude - halfWidth) + 180;
    const end = start + halfWidth * 2;
    arcs.push([start, Math.min(360, end)]);
    if (end >= 360) arcs.push([0, end - 360]);
  }
  arcs.sort((a, b) => a[0] - b[0]);
  let right = arcs[0][1];
  let gap = 0, endOfGap = 0;
  for (const [begin, end] of [...arcs.slice(1), [arcs[0][0] + 360, 360]]) {
    if (begin - right > gap) { gap = begin - right; endOfGap = begin; }
    right = Math.max(right, end);
  }
  const span = 360 - gap;
  const base = mapScale(size, 1);
  const zoom = Math.max(1, Math.min(limit, (size.width - 52) / (Math.max(span, 0.001) * base),
    (size.height - 52) / (Math.max(north - south, 0.001) * base)));
  return { latitude: (north + south) / 2, longitude: wrapLongitude(endOfGap - 180 + span / 2), zoom };
}

// A geodesic disk intersects each parallel in a longitude interval. Sampling those
// intervals avoids a closing line across the date line and handles polar caps.
export function uncertaintyPath(place: Coordinate): string {
  const radius = angularRadius(place.radiusKm ?? 0);
  if (!radius) return '';
  const min = Math.max(-90, place.latitude - radius), max = Math.min(90, place.latitude + radius);
  const west: string[] = [], east: string[] = [];
  for (let i = 0; i <= 48; i++) {
    const lat = min + (max - min) * (1 - Math.cos(i * Math.PI / 48)) / 2;
    const denominator = Math.cos(place.latitude * radians) * Math.cos(lat * radians);
    const numerator = Math.sin(radius * radians / 2) ** 2 - Math.sin((lat - place.latitude) * radians / 2) ** 2;
    const halfWidth = denominator < 1e-15 ? 180
      : 2 * Math.asin(Math.sqrt(Math.min(1, Math.max(0, numerator / denominator)))) / radians;
    west.push((-halfWidth) + ',' + (-lat));
    east.push(halfWidth + ',' + (-lat));
  }
  return 'M' + west.concat(east.reverse()).join(' ') + 'Z';
}

export function visiblePins(places: MapPlace[], camera: Camera, size: Size) {
  const pins: { place: MapPlace; x: number; y: number; anchorX: number; anchorY: number }[] = [];
  const separation = 26;
  for (const place of [...places].sort((a, b) => a.id - b.id)) {
    const { x: anchorX, y: anchorY } = project(place, camera, size);
    if (anchorX < 0 || anchorY < 0 || anchorX > size.width || anchorY > size.height) continue;
    let x = Math.max(12, Math.min(size.width - 12, anchorX));
    let y = Math.max(12, Math.min(size.height - 12, anchorY));
    const occupied = () => pins.some(pin => Math.hypot(pin.x - x, pin.y - y) < separation - 0.01);
    if (occupied()) {
      // Leave the coordinate on the map and fan out individual hit targets around it.
      const rings = Math.ceil(Math.hypot(size.width, size.height) / separation);
      search: for (let ring = 1; ring <= rings; ring++) {
        const steps = 6 * ring;
        for (let i = 0; i < steps; i++) {
          const angle = 2 * Math.PI * i / steps;
          x = anchorX + separation * ring * Math.cos(angle);
          y = anchorY + separation * ring * Math.sin(angle);
          if (x >= 12 && y >= 12 && x <= size.width - 12 && y <= size.height - 12 && !occupied()) break search;
        }
      }
      if (x < 0 || y < 0 || x > size.width || y > size.height) { x = anchorX; y = anchorY; }
    }
    pins.push({ place, x, y, anchorX, anchorY });
  }
  return pins;
}
