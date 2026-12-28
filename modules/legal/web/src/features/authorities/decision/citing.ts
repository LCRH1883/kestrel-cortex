// Citing a place in the decision's own text (server: authorities/cite.py) and pinpoints left on an earlier copy (copies.py).
import { api } from "@caseorg/api-client/api";
import type { AuthorityDetail, PinpointRole } from "../types";
import type { WordsAt } from "./selection";
import type { DecisionCopy, DecisionPiece } from "./types";

/** What was pressed or selected in the decision, waiting in the Cite form. */
export interface CitePlace {
  /** A new form for each press. */
  id: number;
  authorityId: number;
  /** The authority and the reading: numbers typed by a person are kept under it. */
  scope: string;
  runId: number;
  copy: DecisionCopy;
  from: DecisionPiece;
  to: DecisionPiece;
  kind: "para" | "page";
  /** Selected words: the quotation, and for a page exactly what the pinpoint points to. */
  words?: { text: string; at: WordsAt };
}

export interface PlaceBody {
  version: number;
  run_id: number;
  kind: "para" | "page";
  from_key: string;
  to_key: string;
  words: WordsAt | null;
  quote: string;
}

export interface CiteBody extends PlaceBody {
  start: string;
  end: string;
  typed: boolean;
  proposition: string;
  checked: boolean;
  claim: string;
  argument_id: number | null;
  role: PinpointRole;
  note: string;
}

export interface QuoteCheck {
  result: "same" | "same_marked" | "changed" | "absent";
  /** The copy's own wording, when the quotation differs from it. */
  source_words: string;
  hides_negation: boolean;
  parts: { kind: "same" | "yours" | "source"; text: string }[];
}

const post = <T>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });

export const checkQuote = (code: string, authorityId: number, body: PlaceBody) =>
  post<QuoteCheck>(`proceedings/${code}/authorities/${authorityId}/quote-check`, body);

export const saveCite = (code: string, authorityId: number, body: CiteBody) =>
  post<{ authority: AuthorityDetail; pinpoint_id: number; use_id: number | null }>(`proceedings/${code}/authorities/${authorityId}/cite`, body);

export interface CopyComparison {
  pinpoint_id: number;
  anchor_id: number;
  run_id: number;
  found: "same_words" | "same_number" | "several" | "missing";
  can_move: boolean;
  old: { label: string; version: number; page: number | null; text: string };
  /** `start` is "" when the app is not sure of the number in the new copy. */
  new: { label: string; version: number; page: number | null; text: string; start: string; end: string };
  quote_check: QuoteCheck | null;
}

export const comparePin = (code: string, pinId: number) => api<CopyComparison>(`proceedings/${code}/pinpoints/${pinId}/copy`);

export const decidePin = (code: string, c: CopyComparison, action: "use_new" | "keep_old", start = "", end = "") =>
  post<AuthorityDetail>(`proceedings/${code}/pinpoints/${c.pinpoint_id}/copy`, { action, anchor_id: c.anchor_id, run_id: c.run_id, start, end });

/** Get the text of a saved decision from A2AJ, or look for a newer one. Sends its citation and nothing else. */
export const getCopy = (code: string, authorityId: number) =>
  post<{ result: "saved" | "same" | "newer"; authority: AuthorityDetail }>(`proceedings/${code}/research/authorities/${authorityId}/copy`, {});
