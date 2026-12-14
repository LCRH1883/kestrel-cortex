import type { Direction } from "./types";

/** Only sent messages or messages from an identified owner belong on the right. */
export function messageSide(
  message: { sender: string; direction?: Direction; kind?: string },
  owner?: boolean,
) {
  if (message.kind === "system") return "center";
  if (message.direction) return message.direction === "sent" ? "right" : "left";
  if (!message.sender) return "center";
  return owner ? "right" : "left";
}
