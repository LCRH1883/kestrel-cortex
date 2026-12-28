import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import type { InboxRow } from "./types";

export const approvedCodes = (r: InboxRow) => r.proceedings.filter((g) => g.status === "approved");

/** What a message is about, without the "Email:" its evidence title starts with: the Kind says that. */
export const subjectOf = (r: InboxRow) =>
  (r.kind === "email" ? r.title.replace(/^Email: /, "") : r.title) || r.original_filename || "(No subject)";

/** The item in one case: its correspondence, or its evidence details. */
export const inProceeding = (code: string, row: InboxRow) =>
  row.area === "correspondence" ? correspondenceUrl(code, row.label) : evidenceUrl(code, row.label);
