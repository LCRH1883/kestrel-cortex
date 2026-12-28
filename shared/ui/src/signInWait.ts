/** Seconds to wait when the server refused an attempt after too many failures (429); null for any other error. */
export function waitSeconds(error: unknown): number | null {
  const e = error as { status?: number; data?: Record<string, unknown> } | null;
  const seconds = e?.data?.retry_after;
  return e?.status === 429 && typeof seconds === "number" && seconds > 0 ? Math.ceil(seconds) : null;
}

export function waitWords(seconds: number): string {
  if (seconds <= 0) return "You can try again now.";
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const left = seconds >= 60 ? clock : `${seconds} second${seconds === 1 ? "" : "s"}`;
  return `Too many failed attempts. You can try again in ${left}.`;
}
