import { mapScale, project, wrapLongitude, type Camera, type Size } from "@caseorg/ui/geo/geography";
import { lengthLabel, type Feature } from "./mapLayers";

export function MapOverlay({ camera, size, features, draft, picking }: {
  camera: Camera; size: Size; features: Feature[]; draft?: Feature; picking: boolean;
}) {
  const scale = mapScale(size, camera.zoom);
  const world = 360 * scale;
  const labels: { text: string; x: number; y: number }[] = [];
  const groups = new Map<string, string[]>();
  const drafts: string[] = [];
  const dots: { x: number; y: number }[] = [];
  const inView = (x: number, y: number) => x >= 0 && y >= 0 && x <= size.width && y <= size.height;
  for (const feature of draft ? [...features, draft] : features) {
    const { paths, kind, closed, name } = feature;
    // Unwrap adjacent vertices together, including interior rings, before clipping world copies.
    const origin = paths[0][0];
    const anchor = project(origin, camera, size);
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    const rings = paths.map(path => {
      let last = origin.longitude, x = anchor.x;
      return path.map(p => {
        x += wrapLongitude(p.longitude - last) * scale;
        last = p.longitude;
        const y = size.height / 2 + (camera.latitude - p.latitude) * scale;
        left = Math.min(left, x); right = Math.max(right, x);
        top = Math.min(top, y); bottom = Math.max(bottom, y);
        return { x, y };
      });
    });
    if (top > size.height || bottom < 0) continue;
    for (const offset of [0, -world, world]) {
      if (left + offset > size.width || right + offset < 0) continue;
      const key = kind + (closed ? " filled" : "");
      const commands = groups.get(key) ?? [];
      const d = rings.map(ring => "M" + ring.map(p =>
        (p.x + offset).toFixed(1) + " " + p.y.toFixed(1)).join("L") + (closed ? "Z" : "")).join("");
      if (feature === draft) {
        drafts.push(d);
        for (const p of rings[0]) dots.push({ x: p.x + offset, y: p.y });
      } else {
        commands.push(kind === "landmark" ? d + "h0.1" : d);
        groups.set(key, commands);
      }
      if (!name || labels.length >= 45) continue;
      const x = (left + right) / 2 + offset, y = (top + bottom) / 2 - 7;
      const text = name.length > 32 ? name.slice(0, 31) + "…" : name;
      if (inView(x, y) && !labels.some(l => Math.abs(l.y - y) < 18 && Math.abs(l.x - x) < 4 * (l.text.length + text.length) + 10))
        labels.push({ text, x, y });
    }
  }
  const centre = { x: size.width / 2, y: size.height / 2 };
  const scaleText = lengthLabel([camera, { latitude: camera.latitude, longitude: camera.longitude + 72 / scale }]);
  return <g className="atlas-overlay" pointerEvents="none">
    {["park filled", "water filled", "water", "building filled", "street", "area filled", "measurement", "landmark"].map(key => {
      const commands = groups.get(key);
      if (!commands) return null;
      return key.endsWith("filled") ? commands.map((d, i) =>
        <path key={key + i} className={key} d={d} fillRule="evenodd" />) :
        <path key={key} className={key} d={commands.join("")} />;
    })}
    {labels.map(({ text, x, y }, i) => <text key={i} x={x} y={y}>{text}</text>)}
    {drafts.map((d, i) => <path className={draft?.closed ? "area filled" : "measurement"} d={d} key={i} />)}
    {dots.map(({ x, y }, i) => <circle key={i} cx={x} cy={y} r={4} />)}
    {picking && <path d={"M" + (centre.x - 7) + " " + centre.y + "h14m-7 -7v14"} />}
    {scale > 10 && Math.abs(camera.latitude) < 89.99 &&
      <g transform={"translate(" + (size.width - 92) + " 30)"}>
        <path d="M0 -5v5h72v-5" /><text x={36} y={-8}>≈ {scaleText}</text>
      </g>}
  </g>;
}
