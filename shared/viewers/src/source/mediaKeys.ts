// The player's rules without a screen: its keys, the time a person types, speeds, and when the transcript follows.

export const SKIP_S = 10;
export const SLIDER_STEP_S = 5;
export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

export type PlayerAction = "toggle" | "back" | "forward" | "line-up" | "line-down";

/** What has the keyboard: a field being typed in, the time slider, another control, or a line of the transcript. */
export type KeyTarget = "field" | "slider" | "control" | "line" | "other";

/**
 * What a key does while the player or its transcript has the keyboard, or null to leave the key alone. Space keeps
 * its own meaning on a control, and the arrows keep theirs in the slider; nothing happens while someone types.
 */
export function keyAction(key: string, target: KeyTarget, modified = false): PlayerAction | null {
  if (modified || target === "field") return null;
  switch (key) {
    case "k": case "K": return "toggle";
    case "j": case "J": return "back";
    case "l": case "L": return "forward";
    case " ": return target === "control" || target === "line" ? null : "toggle";
    case "ArrowUp": return target === "line" || target === "other" ? "line-up" : null;
    case "ArrowDown": return target === "line" || target === "other" ? "line-down" : null;
    default: return null;
  }
}

/** Seconds from "5:24", "1:02:03", "5:24.5" or plain seconds ("90"); null when it is not a time. */
export function parseTime(text: string): number | null {
  const parts = text.trim().split(":");
  if (parts.length > 3 || !/^\d+(\.\d+)?$/.test(parts[parts.length - 1])) return null;
  const nums = parts.map(Number);
  if (parts.slice(0, -1).some((p) => !/^\d+$/.test(p)) || nums.slice(1).some((n) => n >= 60)) return null;
  return nums.reduce((sum, n) => sum * 60 + n, 0);
}

/** "5:24" or "1:02:03": the time for a person to read, without tenths. */
export function shortClock(seconds: number): string {
  const s = Math.floor(Math.max(0, seconds) + 1e-6);
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** "5 minutes 24 seconds", for a screen reader. */
export function spokenTime(seconds: number): string {
  const s = Math.floor(Math.max(0, seconds) + 1e-6);
  const parts = ([[Math.floor(s / 3600), "hour"], [Math.floor((s % 3600) / 60), "minute"], [s % 60, "second"]] as const)
    .filter(([n]) => n > 0).map(([n, unit]) => `${n} ${unit}${n === 1 ? "" : "s"}`);
  return parts.join(" ") || "0 seconds";
}

/** Index of the line being said at `t`: the last that has started, or -1 before the first. */
export function lineAt(lines: { start: number }[], t: number): number {
  let lo = 0;
  let hi = lines.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].start <= t + 1e-6) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}

/** The time from the start of one line to the end of another, whichever was clicked first. */
export function lineRange(lines: { start: number; end: number }[], a: number, b: number): { start: number; end: number } {
  const [first, last] = a <= b ? [a, b] : [b, a];
  return { start: lines[first].start, end: Math.max(...lines.slice(first, last + 1).map((l) => l.end)) };
}

/** Whether the transcript keeps up with the sound: scrolling by hand stops it, asking for it or moving to a time starts it. */
export function follows(now: boolean, event: "scrolled" | "asked" | "moved"): boolean {
  return event === "scrolled" ? false : event === "asked" || event === "moved" ? true : now;
}

/** Where to scroll so the line is in easy view, or null when it already is. */
export function scrollFor(line: { top: number; height: number }, view: { top: number; height: number }): number | null {
  const at = line.top - view.top;
  if (at >= view.height * 0.1 && at + line.height <= view.height * 0.75) return null;
  return Math.max(0, line.top - view.height * 0.3);
}
