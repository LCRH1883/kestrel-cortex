import { currentDateStyle, styleDate, zoneName, zoneParts } from "@caseorg/ui/time/zoneTime";
import { courtWallParts, wallInput, type AppZone } from "./courtDates";

const app: AppZone = { get name() { return zoneName(); }, parts: (iso) => zoneParts(iso) };

/** A court date's time to show: "14 Jan 2027, 09:30" (all day: "14 Jan 2027"), in the date's own zone. */
export function courtTimeText(iso: string | null | undefined, tz: string | null | undefined, allDay = false): string {
  const p = courtWallParts(iso, tz, app);
  if (!p) return "";
  const day = styleDate(p.y, p.mo, p.d);
  if (allDay) return day;
  const two = (n: number) => String(n).padStart(2, "0");
  return `${day}${currentDateStyle() === "D MMM YYYY" ? "," : ""} ${two(p.h)}:${two(p.mi)}`;
}

/** A court date's time for a datetime-local field ("2027-01-14T09:30"), in the zone the server reads it back in. */
export function courtTimeInput(iso: string | null | undefined, tz: string | null | undefined): string {
  return wallInput(courtWallParts(iso, tz, app));
}
