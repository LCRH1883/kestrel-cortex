/** Wall-clock parts of an instant: year, month, day, hour and minute. */
export type WallParts = { y: number; mo: number; d: number; h: number; mi: number };

/** The app's zone: its name once known, and how it turns an instant into wall-clock parts (the server's rules). */
export type AppZone = { name: string | null; parts: (iso: string) => WallParts | null };

/** Wall-clock parts of an instant in a named zone, from the browser's zone database; null if either is unreadable. */
export function partsInZone(iso: string, timeZone: string): WallParts | null {
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return null;
  try {
    const fmt = new Intl.DateTimeFormat("en-CA", {
      timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    const get = (type: string) => Number(fmt.formatToParts(ms).find((x) => x.type === type)?.value);
    return { y: get("year"), mo: get("month"), d: get("day"), h: get("hour"), mi: get("minute") };
  } catch {
    return null;
  }
}

/**
 * A court date's time as it reads in the date's own zone, which is the zone the server reads a typed time in.
 * Dates in the app's zone (nearly all) use the app's parts, so they read like every other time in the app, by the
 * server's rules (BC kept UTC−7 all year from 2026, which an older browser does not know). A date in another zone
 * uses the browser's rules for that zone. The server sends instants (often in UTC): never read the time off the text.
 */
export function courtWallParts(iso: string | null | undefined, tz: string | null | undefined, app: AppZone): WallParts | null {
  if (!iso) return null;
  if (!tz || !app.name || tz === app.name) return app.parts(iso);
  return partsInZone(iso, tz) ?? app.parts(iso);
}

const pad = (n: number) => String(n).padStart(2, "0");
const day = (p: WallParts) => `${p.y}-${pad(p.mo)}-${pad(p.d)}`;

/** "2027-01-14 09:30", or "2027-01-14" for an all-day date; "" when there is no time. */
export function wallText(p: WallParts | null, allDay = false): string {
  if (!p) return "";
  return allDay ? day(p) : `${day(p)} ${pad(p.h)}:${pad(p.mi)}`;
}

/** "2027-01-14T09:30", the value a datetime-local field shows; "" when there is no time. */
export function wallInput(p: WallParts | null): string {
  return p ? `${day(p)}T${pad(p.h)}:${pad(p.mi)}` : "";
}

/** Only submit a changed wall time. A title edit must retain the original seconds
 * and offset even if this clock reading occurred twice. Clearing the field is explicit. */
export function editedTime(value: string, original?: string, choice?: string): string | null | undefined {
  if (value === original) return undefined;
  if (!value) return null;
  // An answer to a previous prompt must never change a newly typed date.
  const wall = choice?.replace(/[+-]\d\d:\d\d(?::\d\d)?$/, "");
  return choice && (wall === value || wall === value + ":00") ? choice : value;
}
