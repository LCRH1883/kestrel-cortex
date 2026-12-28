/** One chat message as a popped-out item's id: "EV-0007:12", or with the version and reading it was opened in, "EV-0007:12:1:3". */
export interface ChatMessageAt {
  label: string;
  /** The message's number in that reading of the chat. */
  seq: number;
  v?: number;
  gen?: number;
}

/**
 * Give the version and the reading (`gen`) whenever they are known: a new reading can number the messages differently,
 * and a window that is reopened later must still show the message it was opened on.
 */
export function chatMessageId({ label, seq, v, gen }: ChatMessageAt): string {
  return [label, seq, ...(v == null ? [] : gen == null ? [v] : [v, gen])].join(":");
}

/** Read back; null when it is not one. */
export function readChatMessageId(id: string): ChatMessageAt | null {
  const m = /^([^:]+):(\d+)(?::(\d+)(?::(\d+))?)?$/.exec(id);
  return m && { label: m[1], seq: Number(m[2]), v: m[3] ? Number(m[3]) : undefined, gen: m[4] ? Number(m[4]) : undefined };
}
