/** Words and times for a sync a person paused (Settings › Sync, and the sidebar). Pure, tested with node --test. */
import { statusLabel, statusTone, type PeerStatus, type Tone } from "./sync.ts";

export interface SyncPause {
  since: string;
  /** Null: until someone resumes it. */
  until: string | null;
  by: string | null;
  by_you: boolean;
}

/** Records changed here that wait to be sent; "more" when there are over a thousand. */
export interface SyncWaiting {
  count: number;
  more: boolean;
  kinds: { kind: string; count: number }[];
}

export type PauseChoice = "hour" | "morning" | "resume";

const MORNING = 8;
const MINUTE = 60_000;

/** 08:00 tomorrow in the zone the app shows times in. `clock` gives an instant's date and time there. */
export function tomorrowMorning(now: Date, clock: (at: Date) => { d: number; h: number; mi: number }): Date {
  const today = clock(now).d;
  // Quarter by quarter, so a night when the clocks change still ends at 08:00.
  let at = new Date(Math.ceil(now.getTime() / (15 * MINUTE)) * 15 * MINUTE);
  for (let i = 0; i < 4 * 50; i++, at = new Date(at.getTime() + 15 * MINUTE)) {
    const c = clock(at);
    if (c.d !== today && c.h === MORNING && c.mi === 0) return at;
  }
  return new Date(now.getTime() + 24 * 60 * MINUTE);
}

export function pauseUntil(choice: PauseChoice, now: Date, clock: (at: Date) => { d: number; h: number; mi: number }): Date | null {
  if (choice === "hour") return new Date(now.getTime() + 60 * MINUTE);
  return choice === "morning" ? tomorrowMorning(now, clock) : null;
}

/** "Paused by you until 26 Dec 2026, 08:00". */
export function pauseLine(pause: SyncPause, format: (iso: string) => string): string {
  const who = pause.by_you ? " by you" : pause.by ? ` by ${pause.by}` : "";
  return `Paused${who} ${pause.until ? `until ${format(pause.until)}` : "until someone resumes it"}`;
}

/** "14 changes waiting", or that nothing is. */
export function waitingLine(waiting?: SyncWaiting | null): string {
  if (!waiting) return "";
  if (waiting.more) return "More than 1,000 changes waiting";
  if (!waiting.count) return "No changes waiting";
  return `${waiting.count} ${waiting.count === 1 ? "change" : "changes"} waiting`;
}

/** "9 tasks, 5 notes": what is waiting, by kind; the smallest kinds together at the end. */
export function waitingKinds(waiting?: SyncWaiting | null, most = 5): string {
  const kinds = waiting?.kinds ?? [];
  const parts = kinds.slice(0, most).map((k) => `${k.kind}: ${k.count}`);
  const rest = kinds.slice(most).reduce((n, k) => n + k.count, 0);
  if (rest) parts.push(`other: ${rest}`);
  return parts.join(", ");
}

interface PeerState {
  status: PeerStatus;
  pause?: SyncPause | null;
}

/** The sidebar's words and mark: a person's pause comes before what the last run said. */
export const peerLabel = (peer: PeerState): string => (peer.pause ? "Sync paused" : statusLabel(peer.status));
export const peerTone = (peer: PeerState): Tone => (peer.pause ? "warning" : statusTone(peer.status));
