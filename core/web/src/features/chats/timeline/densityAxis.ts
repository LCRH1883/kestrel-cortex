/**
 * The day strip's vertical axis: one unit per day, except that a long stretch with no messages in any chat becomes a
 * short break. One stray date (a phone clock that was wrong for a moment, say 1998 in a 2022 chat) would otherwise
 * stretch the strip over decades and squash every real message into a few pixels. Pure: runs under `node --test`.
 */

const DAY = 86400000;

/** Empty stretches longer than this many days fold into a break. */
export const FOLD_DAYS = 30;
/** Least height of a break, in day units; a break is also at least 3% of the days shown, so it stays visible. */
export const BREAK_UNITS = 4;

export interface AxisPart {
  kind: "days" | "break";
  /** First and last day covered (epoch ms of 00:00 UTC). For a break: the empty days between two days with data. */
  from: number;
  to: number;
  /** Top, in units, and height in units. */
  y: number;
  units: number;
}

export interface Axis {
  parts: AxisPart[];
  units: number;
}

/** ``days``: the days with messages (epoch ms of 00:00 UTC), ascending. */
export function buildAxis(days: number[]): Axis {
  let shown = days.length ? 1 : 0;
  for (let i = 1; i < days.length; i++) {
    const gap = Math.round((days[i] - days[i - 1]) / DAY);
    shown += gap - 1 > FOLD_DAYS ? 1 : gap;
  }
  const breakUnits = Math.max(BREAK_UNITS, Math.round(shown * 0.03));
  const parts: AxisPart[] = [];
  let y = 0;
  let start = days[0];
  for (let i = 1; i <= days.length; i++) {
    const prev = days[i - 1];
    const next = days[i];
    const empty = next == null ? 0 : Math.round((next - prev) / DAY) - 1;
    if (next != null && empty <= FOLD_DAYS) continue;
    const units = Math.round((prev - start) / DAY) + 1;
    parts.push({ kind: "days", from: start, to: prev, y, units });
    y += units;
    if (next != null) {
      parts.push({ kind: "break", from: prev + DAY, to: next - DAY, y, units: breakUnits });
      y += breakUnits;
      start = next;
    }
  }
  return { parts, units: y };
}

/** Top of a day (epoch ms of 00:00 UTC), in units; a day inside a break sits proportionally in it. */
export function yOf(axis: Axis, day: number): number {
  for (const p of axis.parts) {
    if (day > p.to) continue;
    if (day < p.from) return p.y;
    if (p.kind === "days") return p.y + Math.round((day - p.from) / DAY);
    const span = Math.round((p.to - p.from) / DAY) + 1;
    return p.y + (Math.round((day - p.from) / DAY) / span) * p.units;
  }
  return axis.units;
}

/** The day at a height (units): in a break, the first day with messages after it. */
export function dayAt(axis: Axis, y: number): number | null {
  for (const p of axis.parts) {
    if (y >= p.y + p.units) continue;
    if (p.kind === "days") return p.from + Math.max(0, Math.floor(y - p.y)) * DAY;
    return p.to + DAY;
  }
  const last = axis.parts[axis.parts.length - 1];
  return last ? last.to : null;
}
