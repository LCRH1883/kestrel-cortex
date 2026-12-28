import type { Precision } from "../types";
import type { NoteChat } from "./api";

export function canAnnotateChat(chat: NoteChat | null | undefined, readOnly: boolean, privateImport: boolean) {
  return !readOnly && !privateImport && chat?.generation != null;
}

/** Use the recorded clock and precision even when the timeline displays an adjusted time. */
export function eventStart(first: { sent_local: string | null; sent_raw: string; precision: Precision } | undefined, timezone?: string) {
  const local = first?.sent_local?.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(:\d{2})?/);
  if (!local) return { date_text: first?.sent_raw ?? "" };
  const time = first?.precision === "second" && local[3] ? local[2] + local[3] : local[2];
  return { date: local[1], time, timezone: timezone ?? "", date_text: first?.sent_raw ?? "" };
}
