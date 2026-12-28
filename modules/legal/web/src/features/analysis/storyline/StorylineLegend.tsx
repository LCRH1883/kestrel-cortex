import { Popover } from "antd";

/** The foot of the storyline: what a line means, with the full explanation one click away. */
export function StorylineLegend() {
  return (
    <div className="tl-legend">
      <span><i className="sl-key" aria-hidden /> Recorded link</span>
      <span><i className="sl-key sl-key--on" aria-hidden /> Touches the selection</span>
      <span>A line is a recorded link, not proof that one event caused the other.</span>
      <Popover trigger="click" placement="topRight" content={
        <div className="tl-how">
          <p>Each lane is one strand of what you follow.</p>
          <p><b>Hatched mark, “month”, “year” or “between”:</b> the date is only known that far.</p>
          <p><b>“Disputed”:</b> accounts of the event disagree.</p>
          <p><b>Thin arrows:</b> recorded relations between items, also listed under Links. A bold arrow with its name touches the selection.</p>
          <p><b>Dashed outline:</b> linked to the selection.</p>
        </div>
      }>
        <button type="button" className="tl-link tl-how-open">How to read this</button>
      </Popover>
    </div>
  );
}
