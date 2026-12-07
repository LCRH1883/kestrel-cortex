/**
 * Date-times in the app's time zone, using the server's time zone rules.
 *
 * Browsers bring their own time zone database, which can be older than the server's (BC moved
 * to permanent UTC−7 in 2026; an older browser still shows winter times an hour earlier).
 * `loadZoneRules()` fetches the server's offsets once at start-up; every screen formats instants
 * with `formatDateTime` / `formatDate` / `formatTime` so a time reads the same everywhere.
 * Until the rules load (or if they can't), the browser's own zone is used.
 */

type Period = [startMs: number, offsetMinutes: number];

let periods: Period[] | null = null;

/** Fetch the server's zone rules. Resolves even on failure (the browser's zone is then used). */
export async function loadZoneRules(timeoutMs = 2000): Promise<void> {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const res = await fetch("/api/time-zone", { credentials: "same-origin", signal: ctrl.signal });
    clearTimeout(timer);
    if (!res.ok) return;
    const body = (await res.json()) as { periods?: Period[] };
    if (Array.isArray(body.periods) && body.periods.length) periods = body.periods;
  } catch {
    // Offline or not reachable: keep the browser's zone.
  }
}

/** Test hook: set the rules directly. */
export function setZoneRules(p: Period[] | null) {
  periods = p;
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

/** "2026-12-07". A plain date ("2025-01-10") is returned as it is: it has no time zone. */
export function formatDate(input: string | number | Date | null | undefined, fallback = ""): string {
  if (typeof input === "string" && DATE_ONLY.test(input)) return input;
  const p = zoneParts(input);
  return p ? `${p.y}-${pad(p.mo)}-${pad(p.d)}` : fallback;
}

/** "14:30" (or "14:30:05" with seconds). */
export function formatTime(input: string | number | Date | null | undefined, opts: { seconds?: boolean } = {}): string {
  const p = zoneParts(input);
  if (!p) return "";
  return `${pad(p.h)}:${pad(p.mi)}${opts.seconds ? `:${pad(p.s)}` : ""}`;
}

/** "2026-12-07 14:30" (or with seconds). A plain date is returned as it is. */
export function formatDateTime(
  input: string | number | Date | null | undefined,
  opts: { seconds?: boolean; fallback?: string } = {},
): string {
  if (typeof input === "string" && DATE_ONLY.test(input)) return input;
  const p = zoneParts(input);
  if (!p) return opts.fallback ?? "";
  return `${p.y}-${pad(p.mo)}-${pad(p.d)} ${pad(p.h)}:${pad(p.mi)}${opts.seconds ? `:${pad(p.s)}` : ""}`;
}

/** Today's date in the app's zone, "YYYY-MM-DD". */
export function todayInZone(): string {
  return formatDate(Date.now());
}
