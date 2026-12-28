/** When to warn and when to cover the screen. Pure, so it can be tested without a browser. */

/** `limits` in GET /api/auth/session. Null there: this session never ends by itself (desktop, or signed in long ago). */
export interface SessionLimits {
  /** Null: no idle time was chosen. */
  idle_seconds: number | null;
  /** Seconds until the longest sign-in is reached. */
  ends_in: number;
}

export const IDLE_WARNING_MS = 2 * 60_000;
export const END_WARNING_MS = 10 * 60_000;

export type Step =
  | { kind: "none" }
  /** Nobody has typed or clicked for a while. */
  | { kind: "idle"; left: number }
  /** The longest sign-in is nearly reached, whatever anyone does. */
  | { kind: "ending"; left: number }
  | { kind: "over"; why: "idle" | "longest" };

export function nextStep(now: number, lastActive: number, idleMs: number | null, endsAt: number): Step {
  if (now >= endsAt) return { kind: "over", why: "longest" };
  if (idleMs !== null) {
    const left = lastActive + idleMs - now;
    if (left <= 0) return { kind: "over", why: "idle" };
    if (left <= IDLE_WARNING_MS) return { kind: "idle", left };
  }
  return endsAt - now <= END_WARNING_MS ? { kind: "ending", left: endsAt - now } : { kind: "none" };
}

/** "1:45", "0:09" */
export function clock(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
