import { useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type KeyboardEvent, type PointerEvent } from "react";
import { Link } from "react-router-dom";
import { landPath } from "./land110m";
import { fitPlaces, mapScale, maxZoom, project, uncertaintyPath, visiblePins, wrapLongitude,
  type Coordinate, type Camera, type MapPlace, type Size } from "./geography";
import "./placeMap.css";

function gridLines(low: number, high: number, step: number) {
  const values: number[] = [];
  for (let i = Math.ceil(low / step); i <= Math.floor(high / step); i++) values.push(i * step);
  return values;
}

function coordinateLabel(value: number, latitude: boolean) {
  const direction = latitude ? (value < 0 ? "S" : "N") : (value < 0 ? "W" : "E");
  return Number(Math.abs(value).toFixed(5)) + "°" + (value === 0 || Math.abs(value) === 180 ? "" : direction);
}

function Graticule({ camera, size }: { camera: Camera; size: Size }) {
  const scale = mapScale(size, camera.zoom);
  const step = [0.00025, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 45, 90, 180].find(s => s * scale >= 68) ?? 180;
  const halfWidth = Math.min(180, size.width / (2 * scale));
  const south = Math.max(-90, camera.latitude - size.height / (2 * scale));
  const north = Math.min(90, camera.latitude + size.height / (2 * scale));
  const left = size.width / 2 - halfWidth * scale;
  const y = (lat: number) => size.height / 2 + (camera.latitude - lat) * scale;
  return <g className="place-map-grid" aria-hidden="true">
    {gridLines(camera.longitude - halfWidth, camera.longitude + halfWidth, step).map(lon => {
      const x = size.width / 2 + (lon - camera.longitude) * scale;
      return <g key={lon}><line x1={x} x2={x} y1={y(north)} y2={y(south)} />
        {x > left + 44 && x < size.width - 44 && <text x={x + 4} y={y(south) - 5}>{coordinateLabel(wrapLongitude(lon), false)}</text>}</g>;
    })}
    {gridLines(south, north, step).map(lat => <g key={lat}>
      <line x1={left} x2={size.width - left} y1={y(lat)} y2={y(lat)} />
      {y(lat) > 12 && y(lat) < size.height - 18 && <text x={left + 4} y={y(lat) - 4}>{coordinateLabel(lat, true)}</text>}
    </g>)}
  </g>;
}

export function PlaceMap({ places, selectedId, overlay, focus, onPick, hidePins }: {
  places: MapPlace[]; selectedId?: number; hidePins?: boolean;
  overlay?: (camera: Camera, size: Size) => ReactNode;
  focus?: Coordinate[]; onPick?: (point: Coordinate) => void;
}) {
  const surface = useRef<HTMLDivElement>(null);
  const drag = useRef<{ moved?: boolean; id: number; x: number; y: number; camera: Camera } | null>(null);
  const [size, setSize] = useState<Size>({ width: 600, height: 320 });
  const [hoverId, setHoverId] = useState<number>();
  const sourceId = "place-map-" + useId().replace(/[^\w-]/g, "");
  const clipId = sourceId + "-clip";
  useLayoutEffect(() => {
    const element = surface.current;
    if (!element) return;
    function measure() {
      if (element && element.clientWidth && element.clientHeight) {
        setSize({ width: element.clientWidth, height: element.clientHeight });
      }
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const valid = useMemo(() => places.filter(p => Number.isFinite(p.latitude) && Math.abs(p.latitude) <= 90
    && Number.isFinite(p.longitude) && Math.abs(p.longitude) <= 180), [places]);
  const areas = useMemo(() => valid.filter(p => p.radiusKm && p.radiusKm > 0)
    .map(p => ({ place: p, path: uncertaintyPath(p) })), [valid]);
  const fit = useMemo(() => fitPlaces(valid, size), [valid, size]);
  const extentKey = focus ? "focused" : JSON.stringify(valid.map(p => [p.id, p.latitude, p.longitude, p.radiusKm]));
  const [custom, setCustom] = useState<{ extentKey: string; camera: Camera }>();
  const camera = custom?.extentKey === extentKey ? custom.camera : fit;
  const scale = mapScale(size, camera.zoom);
  const pins = hidePins ? [] : visiblePins(valid, camera, size);
  const selected = valid.find(p => p.id === selectedId);
  const selectedLat = selected?.latitude, selectedLon = selected?.longitude;
  useLayoutEffect(() => {
    if (hidePins || selectedLat === undefined || selectedLon === undefined) return;
    setCustom(previous => {
      if (previous?.extentKey !== extentKey) return previous;
      const target = { latitude: selectedLat, longitude: selectedLon };
      const { x, y } = project(target, previous.camera, size);
      if (x >= 12 && x <= size.width - 12 && y >= 12 && y <= size.height - 12) return previous;
      return { extentKey, camera: { ...previous.camera, ...target } };
    });
  }, [selectedId, selectedLat, selectedLon, size, extentKey, hidePins]);

  const focused = useRef<Coordinate[] | undefined>(undefined);
  useLayoutEffect(() => {
    if (focus?.length && focus !== focused.current) {
      focused.current = focus;
      setCustom({ extentKey, camera: fitPlaces(focus, size, focus.length === 1 ? 32768 : maxZoom) });
    }
  }, [focus, size, extentKey]);
  function move(base: Camera, dx: number, dy: number) {
    const unit = mapScale(size, base.zoom);
    setCustom({ extentKey, camera: { ...base, longitude: wrapLongitude(base.longitude + dx / unit),
      latitude: Math.max(-90, Math.min(90, base.latitude - dy / unit)) } });
  }
  function zoom(factor: number) {
    setCustom({ extentKey, camera: { ...camera, zoom: Math.max(1, Math.min(maxZoom, camera.zoom * factor)) } });
  }
  function keyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.target !== event.currentTarget) return;
    switch (event.key) {
      case "ArrowLeft": move(camera, -64, 0); break;
      case "ArrowRight": move(camera, 64, 0); break;
      case "ArrowUp": move(camera, 0, -64); break;
      case "ArrowDown": move(camera, 0, 64); break;
      case "+": case "=": zoom(2); break;
      case "-": zoom(0.5); break;
      case "Enter": if (!onPick) return; onPick({ latitude: camera.latitude, longitude: camera.longitude }); break;
      case "Home": setCustom(undefined); break;
      default: return;
    }
    event.preventDefault();
  }
  function dragStart(event: PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary || event.button !== 0 || (event.target as Element).closest("a")) return;
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, camera };
    event.currentTarget.setPointerCapture(event.pointerId);
    event.currentTarget.focus({ preventScroll: true });
  }
  const half = Math.min(size.width / 2, 180 * scale);
  const earth = { x: size.width / 2 - half, y: size.height / 2 + (camera.latitude - 90) * scale,
    width: 2 * half, height: 180 * scale };
  const activePin = pins.find(pin => pin.place.id === (hoverId ?? selectedId));
  return <div className="place-map">
    <div role="group" aria-label="Map controls" className="place-map-tools">
      <button type="button" aria-label="Zoom out" disabled={camera.zoom <= 1} onClick={() => zoom(0.5)}>−</button>
      <span aria-live="polite">{Number(camera.zoom.toFixed(1))}×</span>
      <button type="button" aria-label="Zoom in" disabled={camera.zoom >= maxZoom} onClick={() => zoom(2)}>+</button>
      <button type="button" onClick={() => setCustom(undefined)}>Fit to view</button>
    </div>
    <div className="place-map-surface" role="region" aria-label="Place map" aria-describedby={sourceId + "-help"}
      ref={surface} tabIndex={0} onKeyDown={keyDown} onPointerDown={dragStart}
      onPointerUp={event => {
        const start = drag.current;
        if (!onPick || start?.id !== event.pointerId || start.moved) return;
        const rect = event.currentTarget.getBoundingClientRect();
        const dx = (event.clientX - rect.left - size.width / 2) / scale;
        const latitude = camera.latitude - (event.clientY - rect.top - size.height / 2) / scale;
        if (Math.abs(dx) <= 180 && Math.abs(latitude) <= 90)
          onPick({ latitude, longitude: wrapLongitude(camera.longitude + dx) });
      }}
      onLostPointerCapture={() => { drag.current = null; }} onPointerMove={event => {
        const start = drag.current;
        if (start?.id !== event.pointerId) return;
        const dx = start.x - event.clientX, dy = start.y - event.clientY;
        if (!start.moved && Math.hypot(dx, dy) < 4) return;
        start.moved = true;
        move(start.camera, dx, dy);
      }}>
      <svg width="100%" height="100%" viewBox={`0 0 ${size.width} ${size.height}`} role="group" aria-label="Mapped places">
        <defs><clipPath id={clipId}><rect {...earth} /></clipPath><path id={sourceId} d={landPath} vectorEffect="non-scaling-stroke" /></defs>
        <g clipPath={`url(#${clipId})`} aria-hidden="true">
          <rect className={camera.zoom > 1024 ? "place-map-detail" : "place-map-ocean"} {...earth} />
          <g transform={`translate(${size.width / 2 - camera.longitude * scale} ${size.height / 2 + camera.latitude * scale}) scale(${scale})`}>
            {camera.zoom <= 1024 && [-360, 0, 360].map(offset => <use key={offset} transform={`translate(${offset} 0)`}
              className="place-map-land" href={"#" + sourceId} />)}
            {[-360, 0, 360].map(offset => <g key={offset} transform={`translate(${offset} 0)`}>
              {!hidePins && areas.map(({ place, path }) => <path className="place-map-area" key={place.id} d={path}
                transform={`translate(${place.longitude} 0)`} vectorEffect="non-scaling-stroke" />)}
            </g>)}
          </g>
          <Graticule camera={camera} size={size} />
          {overlay?.(camera, size)}
        </g>
        {pins.map(({ place, x, y, anchorX, anchorY }) => (x !== anchorX || y !== anchorY) &&
          <line className="place-map-leader" key={place.id} x1={anchorX} y1={anchorY} x2={x} y2={y} />)}
        {pins.map(({ place, x, y }) => <Link to={place.href} key={place.id} className="place-map-pin"
          aria-label={place.label + (place.radiusKm ? `, approximate radius ${place.radiusKm} km` : "")}
          onClick={event => {
            if (onPick) { event.preventDefault(); onPick({ latitude: place.latitude, longitude: place.longitude }); }
          }}
          data-place-id={place.id} aria-current={place.id === selectedId ? "location" : undefined} tabIndex={0}
          onMouseEnter={() => setHoverId(place.id)} onFocus={() => setHoverId(place.id)}
          onMouseLeave={() => setHoverId(undefined)} onBlur={() => setHoverId(undefined)}>
          <title>{place.label}</title>
          <g transform={`translate(${x} ${y})`}>
            <circle className="place-map-hit" r={12} />
            <circle className="place-map-ring" r={9} />
            <circle className="place-map-dot" r={5} />
          </g>
        </Link>)}
        {activePin && <foreignObject className="place-map-label" aria-hidden="true" width={Math.min(220, size.width)} height={28}
          x={Math.max(0, Math.min(size.width - 220, activePin.x - 110))}
          y={activePin.y > 40 ? activePin.y - 38 : activePin.y + 10}>
          <span>{activePin.place.label}</span>
        </foreignObject>}
      </svg>
    </div>
    <div className="place-map-footer"><span id={sourceId + "-help"}>Drag or use arrow keys to pan. {onPick ? "Click a point or press Enter at the centre." : "Tab to a place and press Enter to open it."}</span>
      {!hidePins && areas.length > 0 && <span>Dashed outline · approximate area</span>}
      <span>Map data · Natural Earth</span></div>
  </div>;
}
