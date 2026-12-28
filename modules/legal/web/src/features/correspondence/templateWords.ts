/** Letter templates in words. No React. */
import type { LetterTemplate } from "./api";

const FILLS: Record<string, string> = {
  date: "Date", recipient_name: "Recipient", case_title: "Case name", court_file_number: "Court file number", sender_name: "Your name",
};
/** Other names the built-in templates use for the same things. */
const ALSO: Record<string, string> = { recipient_salutation: "Recipient", court_file: "Court file number", subject: "Subject" };

/** The parts the app fills in, for the form's hint. */
export const PLACEHOLDERS = Object.entries(FILLS).map(([key, label]) => ({ code: `{{${key}}}`, label }));

/** "Dear {{recipient_name}}," as plain words and filled-in parts. An unknown {{name}} keeps its own words. */
export function templateParts(text: string): { text: string; fills: boolean }[] {
  return text.split(/(\{\{\s*\w+\s*\}\})/).filter(Boolean).map((part) => {
    const key = /^\{\{\s*(\w+)\s*\}\}$/.exec(part)?.[1];
    return key ? { text: FILLS[key] ?? ALSO[key] ?? key.replaceAll("_", " "), fills: true } : { text: part, fills: false };
  });
}

/** "Opposing party · built-in": who it is for and where it can be used. */
export function templateWhere(t: Pick<LetterTemplate, "audience_label" | "is_system" | "scope">): string {
  return `${t.audience_label} · ${t.is_system ? "built-in" : t.scope === "global" ? "all cases" : "this case"}`;
}
