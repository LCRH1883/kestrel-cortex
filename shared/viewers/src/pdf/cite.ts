/** The short citation people paste into drafts: “quote” (EV-0012 p. 2). Pure, so it can be tested without a browser. */
export interface CitablePassage {
  label: string;
  quote?: string | null;
  description?: string | null;
  page_start?: number | null;
  page_end?: number | null;
  locator_label?: string | null;
  origin?: string | null;
  kind?: string | null;
}

/** Where the passage is, short: "p. 2", "pp. 2–3", or the source's own locator ("lines 3–4"). */
export function shortWhere(a: CitablePassage): string {
  const pdfLocator = !a.locator_label || /PDF pp?\./.test(a.locator_label);
  if (a.page_start && pdfLocator) {
    return !a.page_end || a.page_end === a.page_start ? `p. ${a.page_start}` : `pp. ${a.page_start}–${a.page_end}`;
  }
  return a.locator_label ?? "";
}

export function shortCitation(a: CitablePassage): string {
  const where = shortWhere(a);
  const origin = a.origin === "ocr" ? ", OCR text" : a.origin === "mixed" ? ", partly OCR"
    : a.kind === "media" && a.quote ? ", recording's transcript" : "";
  const text = (a.quote || a.description || "").replace(/\s+/g, " ").trim();
  const ref = `${a.label}${where ? (where.startsWith("p") ? " " : ", ") + where : ""}${origin}`;
  return `“${text}” (${ref})`;
}

/** What a panel shows of a passage, line by line, or what is described when it has no words. Not for quoting it. */
export const passageText = (a: { quote?: string | null; words?: string | null; description?: string | null }): string =>
  a.words || a.quote || a.description || "";

/** What a list or a map shows of a passage, on one line. To quote it, use `quote`: that is the text of the file. */
export function shownWords(a: { quote?: string | null; words?: string | null }, most = Infinity): string {
  const text = (a.words || a.quote || "").replace(/\s+/g, " ").trim();
  return text.length > most ? `${text.slice(0, most).trimEnd()}…` : text;
}
