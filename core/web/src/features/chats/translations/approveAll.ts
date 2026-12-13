// "Approve all" of a translation layer: what it covers, said in words before and after. It covers the layer's message
// translations still to review and its voice-note transcript translations still to review, except a transcript
// translation made from an earlier text of its transcript. No imports: tested with node --test.

export interface ApproveAllCounts {
  /** Message translations still to review. */
  messages: number;
  /** Transcript translations still to review that "Approve all" covers. */
  transcripts: number;
  /** Transcript translations still to review that it leaves: the transcript was corrected after they were made. */
  outdated: number;
}

const n = (count: number, one: string) => `${count.toLocaleString("en")} ${one}${count === 1 ? "" : "s"}`;

export function approveAllCounts(layer: {
  counts: { candidate: number };
  transcripts?: { to_review: number; outdated?: number } | null;
}): ApproveAllCounts {
  const outdated = Math.max(0, layer.transcripts?.outdated ?? 0);
  return {
    messages: Math.max(0, layer.counts.candidate),
    transcripts: Math.max(0, (layer.transcripts?.to_review ?? 0) - outdated),
    outdated,
  };
}

/** The button: "Approve all 14 to review". */
export const approveAllButton = (c: ApproveAllCounts) => `Approve all ${(c.messages + c.transcripts).toLocaleString("en")} to review`;

/** Asked before anything is approved: how many messages and how many transcripts it covers. */
export function approveAllQuestion(c: ApproveAllCounts): string {
  return `Approve the translations of ${n(c.messages, "message")} and ${n(c.transcripts, "voice-note transcript")}?`;
}

/** Under the question: what approving means, and what is left out. */
export function approveAllNote(c: ApproveAllCounts): string {
  const left =
    c.outdated > 0
      ? ` ${n(c.outdated, "transcript translation")} made from an earlier text of ${c.outdated === 1 ? "its" : "their"} transcript ${c.outdated === 1 ? "is" : "are"} left for you to look at under the voice note.`
      : "";
  return `Each one is marked approved as it stands and the approval is logged under your name.${left}`;
}

/** After it is done, from the server's own counts. */
export function approvedWords(done: { messages: number; transcripts: number }): string {
  return `Approved: the translations of ${n(done.messages, "message")} and ${n(done.transcripts, "voice-note transcript")}.`;
}
