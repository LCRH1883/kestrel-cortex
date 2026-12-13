import type { VersionSummary } from "@caseorg/api-client/api";
import { chatUrl, readerUrl } from "@caseorg/ui/links/urls";
import { formatDate } from "@caseorg/ui/time/zoneTime";

/** Display names for version kinds. */
export const KIND: Record<string, string> = {
  pdf: "PDF",
  csv: "CSV",
  xlsx: "Excel",
  docx: "Word",
  html: "HTML",
  markdown: "Markdown",
  image: "Image",
  email: "Email",
  chat: "Chat",
  mailbox: "Mailbox",
  other: "Other",
};

export const kindLabel = (k: string | null | undefined) => (k ? KIND[k] ?? k : "—");

// Kinds the in-app reader (/c/:code/read/:label) opens; others open as the original file.
const READABLE = new Set(["csv", "xlsx", "pdf", "docx", "html", "markdown", "image"]);

export function bytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function shortDate(s: string | null | undefined) {
  if (!s) return "";
  return formatDate(s, s);
}

export function canRead(v: VersionSummary) {
  return READABLE.has(v.kind) || v.kind === "chat" || (v.kind === "email" && v.extraction?.has_reading_copy);
}

export function readerLink(code: string, label: string, v: VersionSummary) {
  return v.kind === "chat" ? chatUrl(code, label, { v: v.number }) :
    readerUrl(code, label, v.number, v.kind === "pdf" ? 1 : null);
}

export function readingCopyName(v: VersionSummary) {
  return v.extraction?.reading_copy_kind === "fixed_pdf" ? "Fixed PDF" : "OCR reading copy";
}
