export interface Protection {
  /** False in the desktop app, which has its own local sign-in. */
  available: boolean;
  two_step: { on: boolean; since: string | null; recovery_left: number; readable: boolean };
  times: { idle_minutes: number; session_hours: number; idle_choices: number[]; length_choices: number[] };
}

const many = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export function idleWords(minutes: number): string {
  if (minutes === 0) return "Never";
  return minutes % 60 ? many(minutes, "minute") : many(minutes / 60, "hour");
}

export function lengthWords(hours: number): string {
  if (hours % 168 === 0) return many(hours / 168, "week");
  return hours % 24 ? many(hours, "hour") : many(hours / 24, "day");
}

export function recoveryWords(left: number): string {
  if (left === 0) return "None left. Make new ones now.";
  return `${left} left${left <= 3 ? ". Make new ones soon." : ""}`;
}
