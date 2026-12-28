import type { DraftRow } from "./draftsApi";

/** A note lives under Overview → Notes; Word drafts and drafted documents live under Drafts. */
export const isNote = (d: Pick<DraftRow, "format" | "kind">) => d.format === "markdown" && d.kind === "note";
