import assert from "node:assert/strict";
import { test } from "node:test";
import { distanceKm, drawing, insideArea, parseLayer } from "./mapLayers.ts";

const points = [{ longitude: 179.9, latitude: 0 }, { longitude: -179.9, latitude: 0 },
  { longitude: -179.9, latitude: 0.2 }];
function geo(type: string, coordinates: unknown) {
  return JSON.stringify({ type: "FeatureCollection", features: [{ type: "Feature", geometry: { type, coordinates },
    properties: { name: "Hill", leisure: "park" } }] });
}

test("distances take the short path over the date line, with a separate closing edge", () => {
  assert.ok(Math.abs(distanceKm(points) - 44.478) < 0.01);
  assert.ok(Math.abs(distanceKm(points, true) - 75.929) < 0.01);
  assert.equal(distanceKm([]), 0);
});

test("saved analyst drawings preserve direction, length, title and area closure", () => {
  for (const area of [true, false]) {
    const [feature] = parseLayer("drawing.geojson", drawing("Route", points, area));
    assert.equal(feature.kind, area ? "area" : "measurement");
    assert.equal(feature.name, "Route");
    assert.deepEqual(feature.paths[0], area ? [...points, points[0]] : points);
    assert.equal(distanceKm(feature.paths[0]), distanceKm(points, area));
  }
});

test("multipolygons keep interior rings and named streets preserve longitude first", () => {
  const ring = [[1, 2], [1, 3], [3, 2], [1, 2]];
  const hole = [[1.1, 2.1], [1.1, 2.2], [1.2, 2.1], [1.1, 2.1]];
  const [park] = parseLayer("x.geojson", geo("MultiPolygon", [[ring, hole]]));
  assert.equal(park.kind, "park");
  assert.equal(park.paths.length, 2);
  const [road] = parseLayer("x.geojson", geo("MultiLineString", [ring]));
  assert.equal(road.kind, "street");
  assert.deepEqual(road.paths[0][0], { longitude: 1, latitude: 2 });
});

test("malformed and oversized geometries fail before preservation", () => {
  for (const value of [[0, 91], [181, 0], [null, 0], ["1", 1]])
    assert.throws(() => parseLayer("x.geojson", geo("Point", value)), /longitude/);
  assert.throws(() => parseLayer("x.geojson", geo("Polygon", [[[1, 1], [1, 2], [2, 1], [2, 2]]])), /closed/);
  assert.throws(() => parseLayer("x.geojson", geo("MultiPoint", Array(10001).fill([1, 1]))), /smaller/);
  assert.throws(() => parseLayer("x.osm", "<!DOCTYPE osm><osm/>"), /entities/);
});

test("drawn areas include edges and handle both sides of the date line", () => {
  const ring = [...points, { longitude: 179.9, latitude: 0.2 }];
  assert.ok(insideArea(points[0], ring));
  assert.ok(insideArea({ longitude: 180, latitude: 0.1 }, ring));
  assert.ok(insideArea({ longitude: -179.95, latitude: 0.1 }, ring));
  assert.ok(!insideArea({ longitude: 0, latitude: 0.1 }, ring));
  assert.ok(!insideArea({ longitude: 180, latitude: 0.3 }, ring));
});
