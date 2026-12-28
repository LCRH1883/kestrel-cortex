/** An AI translation of a document or page: as a suggestion, and accepted, beside the original. Pure, so it is tested. */
import { languageName } from "../chats/languages/words.ts";

export interface DocumentTranslation {
  id: number;
  /** Null when it is of the whole document. */
  page: number | null;
  language: string;
  text: string;
  /** A person changed the AI's wording when accepting it. */
  edited: boolean;
  provider_name: string;
  model_id: string;
  /** Pages with a part that was not translated, because it is addressed to an AI. */
  left_out?: unknown;
  accepted_by: string;
  accepted_at: string | null;
}

/** "Korean, page 2" or "Korean, whole document". */
export const translationName = (t: { page: number | null; language: string }) =>
  `${languageName(t.language)}, ${t.page ? `page ${t.page}` : "whole document"}`;

/** What to read beside this page (its own translations, then those of the whole document), and the other pages. */
export function translationsFor(rows: DocumentTranslation[], page: number): { here: DocumentTranslation[]; pages: number[] } {
  const own = rows.filter((t) => t.page === page);
  const whole = rows.filter((t) => t.page === null);
  const pages = [...new Set(rows.flatMap((t) => (t.page !== null && t.page !== page ? [t.page] : [])))];
  return { here: [...own, ...whole], pages: pages.sort((a, b) => a - b) };
}

/** "model-x, wording changed · accepted by owner". */
export function translatedByWords(t: DocumentTranslation): string {
  const by = [t.model_id || t.provider_name, t.edited && "wording changed by a person"].filter(Boolean).join(", ");
  return [by, t.accepted_by && `accepted by ${t.accepted_by}`].filter(Boolean).join(" · ");
}

/** A "Translation of a document" suggestion as the Inbox shows it. The text is empty when it is not on this copy. */
export function translationView(payload: Record<string, unknown> | null | undefined) {
  const text = (key: string) => (typeof payload?.[key] === "string" ? (payload[key] as string) : "");
  const page = Number(payload?.page) || null;
  const language = text("language");
  return {
    label: text("label"), document: text("document"), version: Number(payload?.version) || null, page, language,
    name: language ? translationName({ page, language }) : "", text: text("text"),
  };
}
