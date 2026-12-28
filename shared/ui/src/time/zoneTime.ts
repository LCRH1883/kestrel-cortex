/**
 * Date-times in the app's time zone, using the server's time zone rules.
 *
 * Browsers bring their own time zone database, which can be older than the server's (BC moved
 * to permanent UTC−7 in 2026; an older browser still shows winter times an hour earlier).
 * `loadZoneRules()` fetches the server's offsets once at start-up; every screen formats instants
 * with `formatDateTime` / `formatDate` / `formatTime` so a time reads the same everywhere.
 * Until the rules load (or if they can't), the browser's own zone is used.
 *
 * The same request carries this installation's date format (Settings → Date format). Dates are shown in that style;
 * stored values never change, and dates sent back to the server stay YYYY-MM-DD.
 */

import { apiUrl } from "@caseorg/api-client/api";

type Period = [startMs: number, offsetMinutes: number];

let periods: Period[] | null = null;
let zone: string | null = null;

/** How dates are shown, chosen per installation. */
export const DATE_STYLES = ["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "D MMM YYYY"] as const;
export type DateStyle = (typeof DATE_STYLES)[number];
let dateStyle: DateStyle = "D MMM YYYY";

export function isDateStyle(value: unknown): value is DateStyle {
  return typeof value === "string" && (DATE_STYLES as readonly string[]).includes(value);
}

/** Use a date style from now on (Settings → Date format, and tests). */
export function setDateStyle(style: DateStyle) {
  dateStyle = style;
}

export function currentDateStyle(): DateStyle {
  return dateStyle;
}

/** Fetch the server's zone rules. Resolves even on failure (the browser's zone is then used). */
export async function loadZoneRules(timeoutMs = 2000): Promise<void> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(apiUrl("time-zone"), { credentials: "same-origin", signal: ctrl.signal });
    if (!res.ok) return;
    const body = (await res.json()) as { zone?: string; periods?: Period[]; date_format?: string };
    if (isDateStyle(body.date_format)) dateStyle = body.date_format;
    if (Array.isArray(body.periods) && body.periods.length) {
      periods = body.periods;
      zone = typeof body.zone === "string" ? body.zone : null;
    }
  } catch {
    // Keep the browser's zone while offline.
  } finally {
    clearTimeout(timer);
  }
}

/** Test hook: set the rules (and the zone's name) directly. */
export function setZoneRules(p: Period[] | null, name: string | null = null) {
  periods = p;
  zone = p ? name : null;
}

/** The app's zone ("America/Vancouver") once its rules have loaded; null before that or when they could not load. */
export function zoneName(): string | null {
  return zone;
}

function offsetAt(ms: number): number | null {
  if (!periods) return null;
  let lo = 0;
  let hi = periods.length - 1;
  if (ms < periods[0][0]) return periods[0][1];
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (periods[mid][0] <= ms) lo = mid;
    else hi = mid - 1;
  }
  return periods[lo][1];
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const pad = (n: number) => String(n).padStart(2, "0");

interface Parts {
  y: number;
  mo: number;
  d: number;
  h: number;
  mi: number;
  s: number;
}

/** Wall-clock parts of an instant in the app's zone; null for empty or unreadable input. */
export function zoneParts(input: string | number | Date | null | undefined): Parts | null {
  if (input == null || input === "") return null;
  const ms = input instanceof Date ? input.getTime() : typeof input === "number" ? input : Date.parse(input);
  if (Number.isNaN(ms)) return null;
  const off = offsetAt(ms);
  if (off == null) {
    const d = new Date(ms);
    return { y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate(), h: d.getHours(), mi: d.getMinutes(), s: d.getSeconds() };
  }
  const d = new Date(ms + off * 60_000);
  return {
    y: d.getUTCFullYear(),
    mo: d.getUTCMonth() + 1,
    d: d.getUTCDate(),
    h: d.getUTCHours(),
    mi: d.getUTCMinutes(),
    s: d.getUTCSeconds(),
  };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A calendar date in the chosen style: 2026-12-07, 07/12/2026, 12/07/2026 or 7 Dec 2026. */
export function styleDate(y: number, mo: number, d: number, style: DateStyle = dateStyle): string {
  switch (style) {
    case "DD/MM/YYYY":
      return `${pad(d)}/${pad(mo)}/${y}`;
    case "MM/DD/YYYY":
      return `${pad(mo)}/${pad(d)}/${y}`;
    case "D MMM YYYY":
      return `${d} ${MONTHS[mo - 1]} ${y}`;
    default:
      return `${y}-${pad(mo)}-${pad(d)}`;
  }
}

/** A plain date ("2025-01-10") in the chosen style. It has no time zone, so it is never shifted. */
function plainDate(input: string): string {
  const [y, mo, d] = input.split("-").map(Number);
  return styleDate(y, mo, d);
}

/** "2026-12-07" in the app's zone, always in that form: for comparing and sending dates, never for showing them. */
export function zoneDate(input: string | number | Date | null | undefined, fallback = ""): string {
  if (typeof input === "string" && DATE_ONLY.test(input)) return input;
  const p = zoneParts(input);
  return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}` : fallback;
}

/** "7 Dec 2026" (in the chosen date style). A plain date ("2025-01-10") is never shifted: it has no time zone. */
export function formatDate(input: string | number | Date | null | undefined, fallback = ""): string {
  if (typeof input === "string" && DATE_ONLY.test(input)) return plainDate(input);
  const p = zoneParts(input);
  return p ? styleDate(p.y, p.mo, p.d) : fallback;
}

/** "14:30" (or "14:30:05" with seconds). */
export function formatTime(input: string | number | Date | null | undefined, opts: { seconds?: boolean } = {}): string {
  const p = zoneParts(input);
  if (!p) return "";
  return `${pad(p.h)}:${pad(p.mi)}${opts.seconds ? `:${pad(p.s)}` : ""}`;
}

/** "7 Dec 2026, 14:30" (or with seconds), the date in the chosen style. A plain date is never shifted. */
export function formatDateTime(
  input: string | number | Date | null | undefined,
  opts: { seconds?: boolean; fallback?: string } = {},
): string {
  if (typeof input === "string" && DATE_ONLY.test(input)) return plainDate(input);
  const p = zoneParts(input);
  if (!p) return opts.fallback ?? "";
  return `${styleDate(p.y, p.mo, p.d)}${dateStyle === "D MMM YYYY" ? "," : ""} ${pad(p.h)}:${pad(p.mi)}${opts.seconds ? `:${pad(p.s)}` : ""}`;
}
