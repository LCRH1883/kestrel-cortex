/**
 * CF7: words and choices for a document's AI-written summary in the reader. The server decides what may be sent
 * where (caseorg_core/ai/services/summaries.py); this only offers the services that fit. Pure, for node --test.
 */

import type { LeftOutPlace } from "./leftOut.ts";

export interface DocumentSummary {
  id: number;
  version: number;
  text: string;
  provider_name: string;
  model_id: string;
  destination: string;
  partial: boolean;
  /** Pages whose text gives orders to an AI, which the AI was not given. */
  left_out?: LeftOutPlace[];
  made_by: string;
  made_at: string;
  ai_written: true;
}

export interface DocumentSummaryState {
  label: string;
  version: number;
  summary: DocumentSummary | null;
  older: DocumentSummary | null;
  local_only: boolean;
}

interface ProfileLike {
  id: number;
  name: string;
  destination: string;
  enabled?: boolean;
  is_default?: boolean;
}

/** The AI services that may summarise this item: turned on, and local only when it is marked not for court. */
export function summaryProfiles<P extends ProfileLike>(profiles: P[], localOnly: boolean): P[] {
  return profiles.filter((p) => p.enabled !== false && (!localOnly || p.destination === "local_ai"));
}

/** The service chosen first: the default if it fits, else the first that fits. */
export function defaultSummaryProfile<P extends ProfileLike>(usable: P[]): P | null {
  return usable.find((p) => p.is_default) ?? usable[0] ?? null;
}

/** The button's words: Summarise, or Summarise again when there is a summary (current or older). */
export function summariseWords(s: DocumentSummaryState | undefined): string {
  return s?.summary || s?.older ? "Summarise again" : "Summarise";
}

/** A line under an older version's summary. */
export function olderWords(s: DocumentSummaryState): string {
  return s.older ? `This summary is of version ${s.older.version}. The document now has version ${s.version}; summarise it again.` : "";
}

/** "AI-written · model · where it ran". */
export function madeByWords(s: DocumentSummary): string {
  const where = s.destination === "local_ai" ? "on this computer" : s.destination === "hosted_ai" ? "hosted service" : "";
  return ["AI-written", s.model_id || s.provider_name, where].filter(Boolean).join(" · ");
}
