import { formatDate } from "@caseorg/ui/time/zoneTime";

/** Display names for version kinds. */
export const KIND: Record<string, string> = {
  pdf: "PDF",
  docx: "Word",
  html: "HTML",
  markdown: "Markdown",
  image: "Image",
  email: "Email",
  mailbox: "Mailbox",
  other: "Other",
};

export const kindLabel = (k: string | null | undefined) => (k ? KIND[k] ?? k : "—");

// Kinds the in-app reader (/c/:code/read/:label) opens; others open as the original file.
export const READABLE = new Set(["pdf", "docx", "html", "markdown", "image"]);

export function bytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function shortDate(s: string | null | undefined) {
  if (!s) return "";
  return formatDate(s, s);
}

export function readerLink(code: string, label: string, v: number, kind: string) {
  return `/c/${code}/read/${encodeURIComponent(label)}?v=${v}${kind === "pdf" ? "&page=1" : ""}`;
}
