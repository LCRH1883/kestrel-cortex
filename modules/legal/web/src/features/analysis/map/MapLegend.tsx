import { Popover } from "antd";

const SHAPES = [
  ["Incident", "square box"], ["Event", "round box"], ["Source passage", "tag"], ["Evidence use", "slanted box"],
  ["Allegation", "hexagon"], ["Element", "barrel"], ["Proposition", "plain box"], ["Party", "octagon"], ["Authority", "cut corners"],
];

/** A small key on the map; everything else about reading it is one click away. */
export function MapLegend() {
  return (
    <div className="mp-key">
      <span><i className="mp-line" aria-hidden /> Recorded, reviewed</span>
      <span><i className="mp-line mp-line--proposed" aria-hidden /> Proposed</span>
      <span><i className="mp-line mp-line--rejected" aria-hidden /> Rejected</span>
      <span><i className="mp-start" aria-hidden /> Starting point</span>
      <Popover trigger="click" placement="topLeft" content={
        <div className="tl-how">
          <p>Each record says what it is, and its shape says it too:</p>
          <dl className="mp-shapes">
            {SHAPES.map(([kind, shape]) => <div key={kind}><dt>{kind}</dt><dd>{shape}</dd></div>)}
          </dl>
          <p>Arrows point the way the connection was recorded. “Disputed” is written on the connection.</p>
          <p>A thick blue line is on the path you chose. Drag a record to pin it.</p>
          <p>A line is a recorded link, not a finding.</p>
        </div>
      }>
        <button type="button" className="tl-link">How to read the map</button>
      </Popover>
    </div>
  );
}
