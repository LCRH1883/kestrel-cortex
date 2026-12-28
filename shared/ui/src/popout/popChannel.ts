import type { PopItem } from "./popOut";

/**
 * How the main window and its separate windows talk. A message names the main window it belongs to, so two main
 * windows side by side never answer for each other. Only items and addresses are sent, never what they contain.
 */
export type PopMessage =
  | { type: "main-here" | "main-gone" }
  /** Something was saved: the other windows read their data again. */
  | { type: "changed" }
  /** A separate window is open (sent when it opens and when a main window appears). */
  | { type: "pop-here" | "pop-closed"; item: PopItem }
  | { type: "bring-back"; item: PopItem }
  /** A link was followed in a separate window: the main window goes there. */
  | { type: "go"; url: string };

export interface PopChannel { send: (message: PopMessage) => void; close: () => void }

export function popChannel(main: string, hear: (message: PopMessage) => void): PopChannel {
  if (typeof BroadcastChannel === "undefined" || !main) return { send: () => {}, close: () => {} };
  const channel = new BroadcastChannel("caseorg:popout");
  channel.onmessage = (e: MessageEvent<PopMessage & { main: string }>) => {
    if (e.data?.main === main) hear(e.data);
  };
  return { send: (message) => channel.postMessage({ ...message, main }), close: () => channel.close() };
}

const NAME = "caseorg:window";
/** This window's own name, kept while it reloads. */
export function windowName(): string {
  try {
    const kept = sessionStorage.getItem(NAME);
    if (kept) return kept;
    const made = crypto.randomUUID();
    sessionStorage.setItem(NAME, made);
    return made;
  } catch {
    return "main";
  }
}
