// Pure helpers for the AI hint beside a waiting evidence link (tested with node --test).

import type { SuggestionCheck } from "./checkWords.ts";

export type Advice = { state: "off" | "waiting" | "ready" | "none"; direction?: "supports" | "contradicts"; reason?: "model_unsure" };

export const ADVICE_POLL_MS = 2000;
/** The first reading loads the model, which can take a while. After this the hint is quietly left out. */
export const ADVICE_GIVE_UP_MS = 180_000;

/** Only an undecided evidence link gets a hint: one waiting for review that the wording rules left as context. */
export function wantsAdvice(p: { kind: string; status: string; accept_blocked?: string; payload?: Record<string, unknown> | null }) {
  return p.kind === "evidence_use" && p.status === "pending" && !p.accept_blocked && !!p.payload?.link_basis && p.payload.role === "context";
}

export function pollAdvice(advice: Advice | undefined, startedAt: number, now: number): number | false {
  return advice?.state === "waiting" && now - startedAt < ADVICE_GIVE_UP_MS ? ADVICE_POLL_MS : false;
}

/** The AI on this computer read the words and was not sure. An answer kept from before the app noted why says nothing. */
export const aiUnsure = (advice: Advice | undefined): boolean => advice?.state === "none" && advice.reason === "model_unsure";

const AI_UNSURE: SuggestionCheck = {
  code: "ai_unsure", level: "note", short: "AI could not tell.",
  text: "The AI on this computer read these words and was not sure if they support or contradict the fact.",
};

/** What was found, with the note above in the place of "Not for or against yet". Without that note nothing changes. */
export const withAiUnsure = (found: SuggestionCheck[], unsure: boolean): SuggestionCheck[] =>
  unsure ? found.map((c) => (c.code === "no_direction" ? AI_UNSURE : c)) : found;

export function adviceWords(direction: "supports" | "contradicts") {
  return direction === "supports" ? "This passage may support the fact." : "This passage may contradict the fact.";
}
