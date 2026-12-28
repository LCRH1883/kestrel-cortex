/** What on-device AI suggests about why a person matters: its state, and the words the panel shows. */
import type { Proposal } from "@caseorg/core-web/features/ai/types";

export interface WhySuggestionState {
  can_ask: boolean;
  run: { id: string; status: "queued" | "running" | "done" | "failed"; error: string } | null;
  suggestion: Proposal | null;
}

export interface SuggestedSentence {
  text: string;
  /** Places in the suggestion's list of passages. */
  sources: number[];
}

export interface WhyPayload {
  why: string;
  /** What the person had written when this was shown; empty when nothing. */
  yours: string;
  sentences: SuggestedSentence[];
  read: number;
  of: number;
}

/** Null when it is not one, so that a payload of another shape is never half shown. */
export function whyPayload(payload: Record<string, unknown> | null | undefined): WhyPayload | null {
  const p = payload as Partial<WhyPayload> | null | undefined;
  if (typeof p?.why !== "string" || !p.why || !Array.isArray(p.sentences)) return null;
  if (!p.sentences.every((s) => typeof s?.text === "string" && Array.isArray(s.sources) && s.sources.length)) return null;
  return { why: p.why, yours: typeof p.yours === "string" ? p.yours : "", sentences: p.sentences,
    read: Number(p.read) || 0, of: Number(p.of) || 0 };
}

export const isWorking = (state: WhySuggestionState | undefined) =>
  !state?.suggestion && (state?.run?.status === "queued" || state?.run?.status === "running");

/** "AI read 10 of the 23 passages about them.", or nothing when it read them all. */
export const readWords = (p: WhyPayload) => (p.of > p.read ? `AI read ${p.read} of the ${p.of} passages about them.` : "");

export const acceptWords = (p: WhyPayload) => (p.yours ? "Add to mine" : "Accept");

export const sourceWords = (c: { label?: string; page?: number | null }) => `${c.label ?? "Source"}${c.page ? `, p. ${c.page}` : ""}`;
