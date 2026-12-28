import { formatDate } from "@caseorg/ui/time/zoneTime";

/** Hearing times as court wall-clock time (see HearingSection). */

/**
 * Wall-clock court time of a stored hearing, "YYYY-MM-DDTHH:mm". The server sends it in the court's
 * zone with an offset; it is read as written, not converted through the browser's time zone data,
 * which can be older than the server's (e.g. BC's change to permanent UTC−7).
 */
export function courtWallClock(iso: string | null | undefined): string {
  const m = iso?.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/);
  return m ? `${m[1]}T${m[2]}` : "";
}

/** A stored hearing time in court time, in the chosen date style: "10 Jun 2025, 10:00"; "" when unset or unreadable. */
export function formatHearingTime(iso: string | null | undefined): string {
  const [day, time] = courtWallClock(iso).split("T");
  if (!time) return "";
  const date = formatDate(day);
  return `${date}${date === day ? "" : ","} ${time}`;
}

/** Court-local calendar date of a stored hearing time, "YYYY-MM-DD". */
export function hearingDate(iso: string | null | undefined): string {
  return courtWallClock(iso).slice(0, 10);
}
