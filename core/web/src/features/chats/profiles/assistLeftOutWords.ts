/** What an AI asked about a chat was not given, because it is addressed to an AI (server: chats/services/assist_left_out.py). */
export interface AssistLeft {
  /** Numbers of messages of this chat. */
  messages?: number[];
  /** Sender names, titles, file names and accounts, counted only: some may be of another chat. */
  names?: number;
  /** Line numbers of the file, for the question how to read it. */
  lines?: number[];
}

export const SHOWN = 20;

export function leftOutLines(left: AssistLeft | undefined): string[] {
  const messages = left?.messages?.length ?? 0;
  const names = left?.names ?? 0;
  const lines = left?.lines ?? [];
  return [
    messages ? `Text addressed to an AI in ${messages === 1 ? "1 message" : `${messages} messages`} was not given to the AI, so the answer may not be complete.` : "",
    names ? `${names === 1 ? "1 name or title is" : `${names} names or titles are`} addressed to an AI and ${names === 1 ? "was" : "were"} not given to it.` : "",
    lines.length
      ? `${lines.length === 1 ? "Line" : "Lines"} ${lines.slice(0, SHOWN).join(", ")}${lines.length > SHOWN ? ` and ${lines.length - SHOWN} more` : ""} of the file ${lines.length === 1 ? "is" : "are"} addressed to an AI. Only the shape of ${lines.length === 1 ? "that line" : "those lines"} was sent, without the words.`
      : "",
  ].filter(Boolean);
}
