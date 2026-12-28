import { CheckCircleOutlined, ExportOutlined } from "@caseorg/ui/icons";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { LIST_ROW_SELECTOR } from "@caseorg/ui/shell/parts";
import "./research.css";
import {
  getSettings,
  readDocument,
  searchCaseLaw,
  type ExistingRef,
  type ResearchDocument,
  type SearchParams,
  type SnippetSegment,
} from "./types";

/*
 * "Find case law" (Law, ?view=research). View state lives in the URL so Back/Forward work:
 *   rq  query   st  full_text|name   ds  courts (comma list)   from / to  dates   sort
 *   sel  the selected result (citation)   doc  the decision open in the reader (citation)
 *
 * Every request to A2AJ is one the user asked for: one search per submit, one read per opened decision
 * (plus "Load more"), one save. Nothing is prefetched or refetched in the background.
 */

export type Update = (next: Record<string, string | undefined>, replace?: boolean) => void;

// "pf", "prop", "ptext" belong to "AI suggestions" (?view=proposals, see Proposals.tsx) and the "t…" keys to the
// treatment list (?view=treatment, see Treatment.tsx); they are cleared with the rest.
export const RESEARCH_KEYS = ["rq", "st", "ds", "from", "to", "sort", "sel", "doc", "pf", "prop", "ptext", "tf", "tc", "ty", "tp", "tsel", "tdoc"];

/** No automatic refetches: each outbound request must come from a user action. */
export const ONCE = {
  staleTime: Infinity,
  gcTime: 30 * 60 * 1000,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
  refetchOnMount: false,
  retry: false,
} as const;

export const PRIVACY = "Only the words you type and citations are sent to A2AJ; nothing from your case files.";
export const GAP = "Not covered: Ontario Superior Court, Alberta, Quebec";
export const AI_LIMITS =
  "AI searches are limited to 200 characters, refuse party names, evidence labels and contact details, and are logged.";

export function isResearchView(params: URLSearchParams) {
  return params.get("view") === "research";
}

/** Clears every research parameter (used when leaving the research view). */
export function leaveResearch(): Record<string, undefined> {
  return Object.fromEntries([["view", undefined], ...RESEARCH_KEYS.map((k) => [k, undefined])]);
}

export function readSearch(params: URLSearchParams): SearchParams {
  const st = params.get("st") === "name" ? "name" : "full_text";
  const sort = params.get("sort");
  return {
    q: params.get("rq") ?? "",
    search_type: st,
    datasets: (params.get("ds") ?? "").split(",").filter(Boolean),
    start_date: params.get("from") ?? "",
    end_date: params.get("to") ?? "",
    sort: sort === "newest_first" || sort === "oldest_first" ? sort : "default",
  };
}

export function useSettings() {
  return useQuery({ queryKey: ["research-settings"], queryFn: getSettings, staleTime: 60_000, retry: false });
}

export function useSearch(code: string, p: SearchParams, enabled: boolean) {
  return useQuery({
    queryKey: ["research-search", code, p],
    queryFn: () => searchCaseLaw(code, p),
    enabled: enabled && !!p.q.trim(),
    ...ONCE,
  });
}

export function useDocument(code: string, citation: string, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: ["research-doc", code, citation],
    queryFn: ({ pageParam }) => readDocument(code, citation, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last: ResearchDocument) => (last.has_more ? last.end : undefined),
    enabled: enabled && !!citation,
    ...ONCE,
  });
}

/** Search snippet: hits as <mark> + bold. Plain React text nodes only (the server already stripped markup). */
export function Snippet({ segments }: { segments: SnippetSegment[] }) {
  return (
    <>
      {segments.map((s, i) =>
        s.hit ? (
          <mark key={i} className="rs-hit">
            <b>{s.text}</b>
          </mark>
        ) : (
          <span key={i}>{s.text}</span>
        ),
      )}
    </>
  );
}

export function SavedLink({ code, existing }: { code: string; existing: ExistingRef }) {
  return (
    <RefLink to={authorityUrl(code, existing.id)} title={`Saved as ${existing.citation}. Open the authority`} className="rs-saved">
      <CheckCircleOutlined aria-hidden /> Saved
    </RefLink>
  );
}

export function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" title={href} className="rs-ext">
      <ExportOutlined aria-hidden /> {children}
    </a>
  );
}

/** ↑/↓ move focus through the result rows; Enter opens one (opening replaces the list, so arrows don't). */
export function focusNav(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = Array.from(e.currentTarget.querySelectorAll<HTMLElement>(LIST_ROW_SELECTOR));
  if (!rows.length) return;
  e.preventDefault();
  const at = rows.indexOf(document.activeElement as HTMLElement);
  rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
}

// ---------------------------------------------------------------- off

export function withoutDoc(params: URLSearchParams) {
  const s = new URLSearchParams(params);
  s.delete("doc");
  return s.toString();
}

// ---------------------------------------------------------------- search form
