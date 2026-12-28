/**
 * Is the app's server reachable? `api()` reports what it sees: a network failure or a 503 "database_unavailable"
 * marks the connection down; any answer marks it up again. The reconnect banner (ConnectionBanner) shows while it
 * is down and polls /api/health/ready until the server answers.
 */
export type ConnectionState = "up" | "down";

let state: ConnectionState = "up";
let downSince: number | null = null;
const listeners = new Set<(s: ConnectionState) => void>();

export function connectionState(): ConnectionState {
  return state;
}

/** Milliseconds since the connection went down (0 when up). */
export function downFor(now = Date.now()): number {
  return downSince === null ? 0 : now - downSince;
}

function set(next: ConnectionState) {
  if (next === state) return;
  state = next;
  downSince = next === "down" ? Date.now() : null;
  listeners.forEach((l) => l(next));
}

export const reportDown = () => set("down");
export const reportUp = () => set("up");

export function onConnectionChange(listener: (s: ConnectionState) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Plain words for an error the server sent, or for no answer at all. Never the server's raw text. */
export const RECONNECTING = "The app is reconnecting to your data. It will be back in a moment.";
export const SERVER_ERROR = "Something went wrong on our side. Nothing you saved was lost.";

export function friendlyMessage(status: number, data: Record<string, unknown> | undefined, statusText: string): string {
  const detail = typeof data?.detail === "string" ? data.detail : "";
  if (status === 0 || status === 502 || status === 504 || data?.code === "database_unavailable") return RECONNECTING;
  if (status >= 500) {
    const ref = typeof data?.reference === "string" ? ` (reference ${data.reference})` : "";
    return (data?.code === "server_error" && detail ? detail : SERVER_ERROR) + ref;
  }
  // Django's own words for a missing record name the table.
  if (detail && !/ matches the given query\.$/.test(detail)) return detail;
  if (status === 404) return "Not found.";
  if (status === 403) return "You don't have access to this.";
  if (status === 401) return "Please sign in again.";
  return statusText && !/^\s*</.test(statusText) ? statusText : "That didn't work.";
}

/** Should a query try again by itself? Yes while the server is unreachable (it restarts on its own). */
export function isTransient(status: number, data?: Record<string, unknown>): boolean {
  return status === 0 || status === 502 || status === 503 || status === 504 || data?.code === "database_unavailable";
}
