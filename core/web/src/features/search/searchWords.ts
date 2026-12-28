import type { BinderChip, ResultKind, SearchMode, SearchResult } from "./searchApi";

/* The words the search screen uses for ways to match, kinds of result and where a result sits. */

export type ModeChoice = { key: SearchMode; label: string; hint: string };
/** Every way to match, in the order "More options" lists them. */
export const MODES: ModeChoice[] = [
  { key: "auto", label: "Smart", hint: "Labels and references first (EV-0042, C-2, a binder tab), then your words." },
  { key: "literal", label: "Exact phrase", hint: "Only passages with these words in this order." },
  { key: "text", label: "Keywords", hint: "Each word anywhere in source text, OCR, notes, claims and pleadings." },
  { key: "exact", label: "Labels and references only", hint: "Evidence and case labels, binder locations, claim IDs, paragraph and file numbers." },
  { key: "fuzzy", label: "Similar spelling", hint: "Spelling variants in source text and names." },
  { key: "semantic", label: "Similar meaning", hint: "Finds related passages, including across languages. Read the cited passage to see whether it answers your question." },
  { key: "hybrid", label: "Words and meaning", hint: "Keywords and similar meaning together, references first. Needs meaning search set up in Settings." },
];

const KIND_LABEL: Record<string, string> = {
  evidence_passage: "Passage",
  evidence_item: "Document",
  binder_location: "Binder location",
  claim: "Claim",
  pleading_paragraph: "Court document paragraph",
  draft: "Draft",
  proceeding: "Case details",
  authority: "Case law",
  argument: "Argument",
  proposition: "Proposition",
  incident: "Incident",
  inference: "Reasoning step",
  analysis_term: "Search term",
  chronology: "Chronology",
  event: "Event",
  person: "Person",
  correspondence: "Correspondence",
  approved_snippet: "Approved snippet",
  chat_transcript: "Voice-note transcript",
  task: "Task",
};

/** What one result is, e.g. "Event". */
export function kindLabel(kind: ResultKind): string {
  return KIND_LABEL[kind] ?? kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

export const SOURCE_STATE_HINT: Record<string, string> = {
  "source-linked": "Every quotation in this note is still word-for-word from its source.",
  "source-linked, edited": "A quotation in this note was changed; it no longer matches the source word-for-word.",
};

const MATCH_LABEL: Record<string, string> = {
  exact_label: "Exact label",
  literal: "Exact phrase",
  date: "Same date",
  keyword: "Word in the text",
  substring: "Part of a word",
  operator: "Message or file details",
  filter: "Filter",
  similar_spelling: "Similar spelling",
  meaning: "Similar meaning",
};

/** Why a result was found, e.g. "Word in the text, similar meaning". */
export function matchText(match: string[]): string {
  return match
    .map((m) => MATCH_LABEL[m] ?? m)
    .map((words, i) => (i ? words.charAt(0).toLowerCase() + words.slice(1) : words))
    .join(", ");
}

/** Where in its source a result sits: a page, a sheet's row, or a transcript's page and line. */
export function placeText(r: SearchResult): string | null {
  if (r.locator?.kind === "section" || r.locator?.kind === "sheet_row" || r.locator?.kind === "transcript") {
    return r.locator.label ?? null;
  }
  return r.page != null ? `Page ${r.page}` : null;
}

/** The open button's words. */
export function openLabel(r: SearchResult) {
  if (r.url.includes("/read/")) return "Open in reader";
  if (r.locator?.kind === "transcript") return "Open transcript";
  if (r.kind === "draft") return "Open note";
  if (r.kind === "claim" || r.kind === "pleading_paragraph") return "Open claim";
  return "Open";
}

/** The record a result stands for, as the linking service names it; undefined when it has none. */
export function resultSource(r: SearchResult, code: string) {
  const url = new URL(r.url, "https://local.invalid");
  if (!url.pathname.startsWith(`/c/${code}/`)) return;
  if (r.kind === "claim" && r.local_id) return `claim:${r.local_id}`;
  if (r.kind === "draft" && r.id) return `draft:${r.id}`;
  if (r.area && r.kind === "evidence_passage") return; // words inside a letter or an email: its own row has the links
  if (r.label && ["evidence_item", "evidence_passage", "binder_location"].includes(r.kind)) {
    return `evidence:${r.label}`;
  }
  const [, , , page, key] = url.pathname.split("/");
  if (page === "chats" && key && !["compare", "timeline"].includes(key)) return `chat:${decodeURIComponent(key)}`;
  if (page === "correspondence" && key) return key.startsWith("letter-") ? `letter:${key.slice(7)}` : `mail:${decodeURIComponent(key)}`;
  if (page === "documents" && key) return `document:${key}`;
  if (page === "applications" && key) return `application:${key}`;
  const params = url.searchParams;
  for (const [path, param, kind] of [
    ["chronology", "event", "event"], ["people", "person", "person"], ["tasks", "id", "task"],
    ["authorities", "arg", "argument"], ["authorities", "id", "authority"], ["binders", "edition", "binder"],
    ["analysis", "proposition", "proposition"], ["legislation", "section", "section"],
  ]) if (page === path && params.has(param)) return `${kind}:${params.get(param)}`;
}

export function binderText(b: BinderChip): string {
  const parts = [
    b.edition != null ? `Ed ${b.edition}` : null,
    b.volume != null ? `Vol ${b.volume}` : null,
    b.tab ? `Tab ${b.tab}` : null,
    b.leaf != null ? `Leaf ${b.leaf}` : null,
  ].filter(Boolean);
  const printed = b.printed_label ? ` (printed ${b.printed_label})` : "";
  return `${b.binder ? `${b.binder}: ` : ""}${parts.join(" · ")}${printed}`;
}

/** Results shown in the source's own words, in the reading typeface. */
export function isQuote(r: SearchResult): boolean {
  return r.kind === "evidence_passage" || r.kind === "pleading_paragraph";
}

/** Some results carry their label at the start of the title ("INC-1 · Balcony work stopped"): the two apart. */
export function splitLabel(title: string): [label: string, title: string] {
  const m = /^([A-Za-z]{1,6}-?\d+) · (.+)$/s.exec(title);
  return m ? [m[1], m[2]] : ["", title];
}
