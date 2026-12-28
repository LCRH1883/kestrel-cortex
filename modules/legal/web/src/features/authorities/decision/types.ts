// The text of a decision's saved copy, cut into the court's paragraphs (server: authorities/decision_text.py).
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type { CiteFormatted } from "@caseorg/core-web/features/drafts/cite/citeApi";

export type DecisionState = "no_copy" | "hidden" | "not_ready" | "none" | "numbered" | "partly";

export interface DecisionPart {
  block: string;
  page: number | null;
  start: number;
  end: number;
  text: string;
  quoted: boolean;
  heading: boolean;
}

export interface DecisionPiece {
  key: string;
  /** Printed number, only when the app is sure of it. */
  number: string;
  /** "text" is a piece without a number: what stands before the first one, or a page of an unnumbered copy. */
  state: "read" | "check" | "text";
  reason: string;
  /** What the app read where it is not sure. Never shown as the number. */
  read_as: string;
  page: number | null;
  parts: DecisionPart[];
}

export interface DecisionCopy {
  label: string;
  version: number;
  latest_version: number;
  kind: string;
  ocr: boolean;
  unofficial: boolean;
}

export interface DecisionAnswer {
  state: DecisionState;
  copy: DecisionCopy | null;
  reading?: "waiting" | "failed";
  run_id: number | null;
  counts: { read: number; check: number } | null;
  last_number: number | null;
  paragraphs: DecisionPiece[];
  pins: { id: number; keys: string[] }[];
  has_more: boolean;
}

/** Under the authority's own key, so whatever refreshes the authority (a new pinpoint, another copy) refreshes this. */
export function useDecision(code: string, authorityId: number) {
  return useInfiniteQuery({
    queryKey: ["authority", code, authorityId, "text"],
    queryFn: ({ pageParam }) =>
      api<DecisionAnswer>(`proceedings/${code}/authorities/${authorityId}/text${pageParam ? `?after=${pageParam}` : ""}`),
    initialPageParam: "",
    getNextPageParam: (last) => (last.has_more ? last.paragraphs.at(-1)?.key : undefined),
    refetchInterval: (q) => {
      const first = q.state.data?.pages[0];
      return first?.state === "not_ready" && first.reading === "waiting" ? 4000 : false;
    },
  });
}

/** The citation of one paragraph or a range, without saving a pinpoint. `typed`: a person typed one of the numbers. */
export function formatParagraphs(code: string, authorityId: number, at: { start: string; end: string; typed: boolean }) {
  const p = new URLSearchParams({ authority: String(authorityId), pin_kind: "para", pin_start: at.start });
  if (at.end) p.set("pin_end", at.end);
  if (at.typed) p.set("typed", "1");
  return api<CiteFormatted>(`proceedings/${code}/cite/format?${p}`);
}
