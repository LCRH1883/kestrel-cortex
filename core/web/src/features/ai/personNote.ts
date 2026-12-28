/** A "Why a person matters" suggestion in Inbox → AI suggestions: its text, and the user's own words it would join. */
export function personNoteView(payload: Record<string, unknown> | null | undefined): { why: string; yours: string } {
  const text = (key: string) => (typeof payload?.[key] === "string" ? (payload[key] as string) : "");
  return { why: text("why"), yours: text("yours") };
}

/** What is sent on accept: the text, and the words that were on screen, so that nothing written since is lost. */
export const personNotePayload = (payload: Record<string, unknown>, edited?: Record<string, unknown>) => {
  const { why, yours } = personNoteView(payload);
  return { why: typeof edited?.why === "string" ? edited.why : why, yours };
};
