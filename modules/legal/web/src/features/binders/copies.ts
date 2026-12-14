// The list of exhibit copies of chat messages (Binders): what is asked of the server and the words for a row.
// No imports: tested with node --test.

export const COPIES_PAGE_SIZE = 50;

/** One page of `GET proceedings/<code>/chat-exhibits`, newest copy first. */
export interface CopyPage<Row> {
  exhibits: Row[];
  count: number;
  page: number;
  page_size: number;
}

/** What a copy printed beside the messages, as recorded when it was made. */
export interface CopyPrinted {
  pages: number;
  translations: boolean;
  transcripts: number;
  /** Translations of transcripts printed; absent on a copy listed by an older server. */
  transcript_translations?: number;
  files: number;
}

export const copiesPath = (code: string, page = 1, pageSize = COPIES_PAGE_SIZE) =>
  `proceedings/${code}/chat-exhibits?page=${Math.max(1, page)}&page_size=${pageSize}`;

const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** "Translations · 2 transcripts · 1 transcript translation · 3 files", or "Messages only". */
export function printedWords(c: CopyPrinted): string {
  const parts = [
    c.translations ? "Translations" : "",
    c.transcripts > 0 ? count(c.transcripts, "transcript") : "",
    (c.transcript_translations ?? 0) > 0 ? count(c.transcript_translations!, "transcript translation") : "",
    c.files > 0 ? count(c.files, "file") : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "Messages only";
}

/** "Source changed (2)" for the mark beside a copy with two warnings, or "" when its sources are as they were. */
export const warningWords = (n: number): string => (n > 0 ? `Source changed (${n})` : "");

/** "3 of 12 on this page have a changed source", for the toolbar; "" when none has. */
export function changedWords(changed: number, shown: number): string {
  if (!changed) return "";
  return `${changed} of ${shown} on this page ${changed === 1 ? "has" : "have"} a changed source`;
}
