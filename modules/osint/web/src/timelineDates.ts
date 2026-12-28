export type DatePrecision = "day" | "month" | "year" | "range" | "unknown";
export interface EventDates {
  precision: DatePrecision; date_start: string | null; date_end: string | null; approximate: boolean;
}

const day = new Intl.DateTimeFormat(undefined, { timeZone: "UTC", year: "numeric", month: "short", day: "numeric" });
const month = new Intl.DateTimeFormat(undefined, { timeZone: "UTC", year: "numeric", month: "long" });

export function eventDateLabel(event: EventDates) {
  if (!event.date_start || event.precision === "unknown") return "Date unknown";
  const first = new Date(event.date_start + "T00:00:00Z");
  let text: string;
  switch (event.precision) {
    case "year": text = event.date_start.slice(0, 4); break;
    case "month": text = month.format(first); break;
    case "range": text = day.format(first) + " – " + day.format(new Date(event.date_end! + "T00:00:00Z")); break;
    default: text = day.format(first);
  }
  return event.approximate ? "Approx. " + text : text;
}
