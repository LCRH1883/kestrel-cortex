import { Popover } from "antd";

/** The foot of the timeline: what the marks mean, with the full explanation one click away. */
export function TimelineLegend() {
  return (
    <div className="tl-legend">
      <span><i className="tl-key" aria-hidden /> Known date</span>
      <span><i className="tl-key tl-key--uncertain" aria-hidden /> Only the month or year is known</span>
      <span><i className="tl-key tl-key--disputed" aria-hidden /> Accounts disagree</span>
      <span><i className="tl-key tl-key--account" aria-hidden /> Later account</span>
      <Popover trigger="click" placement="topRight" content={
        <div className="tl-how">
          <p><b>Solid mark:</b> an event at the date it happened.</p>
          <p><b>Outlined mark, “Later account”:</b> an account placed by when it was given, with the date it describes.</p>
          <p><b>Hatched mark, “month”, “year” or “between”:</b> the date is only known that far, and no day is implied.</p>
          <p><b>“Disputed”:</b> accounts of the event disagree.</p>
          <p><b>Dashed outline:</b> linked to the selection.</p>
          <p>Select an event with a known day to drag it to a new date. You confirm before it is saved.</p>
        </div>
      }>
        <button type="button" className="tl-link tl-how-open">How to read this</button>
      </Popover>
    </div>
  );
}
