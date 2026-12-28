// Pure helpers for the ✦ AI view job "Suggest edits" on a draft (tested with node --test).

/** The list fields this reads (a DraftRow from the drafts list). */
export interface DraftRowLike {
  id: number;
  title: string;
  format: string;
  restricted: boolean;
}

/**
 * Whether AI can suggest tracked edits to this draft, or the one plain line that says why not: edits are written as
 * Word tracked changes, and a draft that may not be used here (a source was withdrawn) is read-only.
 */
export function draftEditState(row: DraftRowLike | undefined): { ok: true } | { ok: false; why: string } {
  if (!row) return { ok: false, why: "Open a draft to ask AI for suggested edits." };
  if (row.format !== "docx")
    return {
      ok: false,
      why: "AI suggests edits as Word tracked changes. To use it on this note, use Details → Convert to Word copy.",
    };
  if (row.restricted) return { ok: false, why: "This draft is read-only here, so AI cannot suggest edits to it." };
  return { ok: true };
}
