import assert from "node:assert/strict";
import { test } from "node:test";
import { fitPlaces, project, uncertaintyPath, visiblePins, type MapPlace } from "./geography.ts";

const size = { width: 450, height: 280 };
const place = (id: number, latitude: number, longitude: number): MapPlace =>
  ({ id, latitude, longitude, href: "/place/" + id, label: "Place " + id });

test("fit crosses the date line and preserves separate link targets for overlapping pins", () => {
  const places = [place(1, 45, 179.8), place(2, 45, -179.8), place(3, 45, -179.8)];
  const camera = fitPlaces(places, size);
  assert.equal(Math.abs(camera.longitude), 180);
  assert.ok(camera.zoom > 1);
  const pins = visiblePins(places, camera, size);
  assert.deepEqual(pins.map(p => p.place.href), ["/place/1", "/place/2", "/place/3"]);
  for (const [i, p] of pins.entries()) {
    for (const other of pins.slice(i + 1)) assert.ok(Math.hypot(other.x - p.x, other.y - p.y) >= 25);
    assert.deepEqual([p.anchorX, p.anchorY], Object.values(project(p.place, camera, size)));
  }
});

test("uncertainty around a polar observation includes the pole at every longitude and fits on screen", () => {
  const observation = { ...place(1, 89.8, -170), radiusKm: 60 };
  const camera = fitPlaces([observation], size);
  const path = uncertaintyPath(observation);
  assert.ok(path.includes("-180,-90") && path.includes("180,-90"));
  assert.doesNotMatch(path, /NaN|Infinity/);
  for (const longitude of [-180, 0, 179.99]) {
    const { x, y } = project({ latitude: 90, longitude }, camera, size);
    assert.ok(x >= 0 && x <= size.width && y >= 0 && y <= size.height);
  }
  assert.equal(uncertaintyPath({ ...observation, radiusKm: 0 }), "");
});

test("street-level focus keeps a small region crossing the date line on screen", () => {
  const points = [place(1, 2, 179.999), place(2, 2.001, -179.999)];
  assert.equal(fitPlaces(points, size).zoom, 12);
  const camera = fitPlaces(points, size, 131072);
  assert.ok(camera.zoom > 10000);
  for (const point of points) {
    const { x, y } = project(point, camera, size);
    assert.ok(x >= 25 && x <= size.width - 25 && y >= 25 && y <= size.height - 25);
  }
});
