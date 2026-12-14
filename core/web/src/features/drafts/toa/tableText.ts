// The table of authorities as text for the clipboard, built from drafts/<id>/authorities.
// Formatting of each citation comes from the server (McGill-style); this only lays out the parts.
import type { DraftAuthorities, ToaLegislation } from "../draftsApi";

export const TOA_HEADING = "Table of authorities";

// Same part headings as the server's inserted table (server/lawcite/services.py).
const PART_CASES = "Part I – Case law";
const PART_LEGISLATION = "Part II – Legislation";

/** Entries of a table are marked toa=1 so the table itself is not counted as citations. */
function tableUrl(url: string): string {
  return url + (url.includes("?") ? "&" : "?") + "toa=1";
}

function withSections(citation: string, l: ToaLegislation): string {
  return l.sections.length ? `${citation}, ${l.sections.join(", ")}` : citation;
}

/** Plain text: headings and one citation per line (italics are lost). */
export function toaPlainText(t: DraftAuthorities): string {
  const out: string[] = [TOA_HEADING, ""];
  if (t.cases.length) {
    out.push(PART_CASES, "");
    t.cases.forEach((c) => out.push(c.citation_text));
    out.push("");
  }
  if (t.legislation.length) {
    out.push(PART_LEGISLATION, "");
    t.legislation.forEach((l) => out.push(withSections(l.citation_text, l)));
    out.push("");
  }
  return out.join("\n").trimEnd() + "\n";
}

/** Markdown, laid out like the inserted table: each entry a link that still resolves inside the app. */
export function toaMarkdown(t: DraftAuthorities): string {
  const out: string[] = [`## ${TOA_HEADING}`, ""];
  if (t.cases.length) {
    out.push(`### ${PART_CASES}`, "");
    t.cases.forEach((c) => out.push(`- [${c.citation_markdown}](${tableUrl(c.url)})`));
    out.push("");
  }
  if (t.legislation.length) {
    out.push(`### ${PART_LEGISLATION}`, "");
    t.legislation.forEach((l) => out.push(`- ${withSections(`[${l.citation_markdown}](${tableUrl(l.url)})`, l)}`));
    out.push("");
  }
  return out.join("\n").trimEnd() + "\n";
}

/** Warnings that mean the authority may not support the point at all; the rest ask for a check. */
export function warningLevel(w: string): "bad" | "warn" {
  return /negative treatment|repealed/i.test(w) ? "bad" : "warn";
}
