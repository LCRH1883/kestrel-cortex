// Types and calls mirroring the capture endpoints in server/authorities (capture-preview, capture).

import { api } from "@caseorg/api-client/api";
import type { AuthorityDetail, AuthoritySummary, ParseReferenceResult, PinpointRole } from "@caseorg/legal-web/features/authorities/types";
import type { CapturedPage } from "./bookmarklet";

export interface CapturePreview {
  /** The CanLII reading of the address (or, when it isn't CanLII, of the title). */
  reference: ParseReferenceResult;
  /** From the page title, site suffixes and a trailing citation removed. */
  style_of_cause: string;
  /** The page address when http(s) and short enough to keep; "" otherwise. Kept as text, never fetched. */
  source_url: string;
  /** Paragraph(s) detected at the start of the highlighted text. */
  paragraph: { start: string; end: string } | null;
  /** The highlighted text, whitespace collapsed, ≤ 1000 chars. */
  quote: string;
  quote_truncated: boolean;
  existing: AuthoritySummary | null;
}

export interface CaptureIn {
  authority_id?: number;
  authority?: Record<string, unknown>;
  pinpoint?: { kind?: "para" | "page"; start: string; end?: string; proposition: string; quote?: string };
  case_note?: string;
  attach?: { claim?: string; argument_id?: number; role?: PinpointRole };
}

export interface CaptureOut {
  authority: AuthorityDetail;
  pinpoint_id: number | null;
  use_id: number | null;
}

export function capturePreview(code: string, page: CapturedPage) {
  return api<CapturePreview>(`proceedings/${code}/authorities/capture-preview`, {
    method: "POST",
    body: JSON.stringify(page),
  });
}

export function capture(code: string, body: CaptureIn) {
  return api<CaptureOut>(`proceedings/${code}/authorities/capture`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}
