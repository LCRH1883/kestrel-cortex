/** Do these two agree? What a person answered, in words. Nothing here is worked out by the app. */

export type Answer = "agrees" | "conflicts" | "not_settled";
export type PairAnswer = {
  id: number;
  first: number;
  second: number;
  answer: Answer;
  reason: string;
  by: string;
  at: string;
  /** A quote no longer reads as it did when the answer was given. */
  changed: boolean;
};

export const ANSWERS: { value: Answer; label: string }[] = [
  { value: "agrees", label: "They agree" },
  { value: "conflicts", label: "They conflict" },
  { value: "not_settled", label: "Does not settle it" },
];

export const answerWords = (answer: Answer) => ANSWERS.find((a) => a.value === answer)!.label;

/** The answers given for two statements, whichever of them is on the left. Newest first, as the server sends them. */
export const answersFor = (all: PairAnswer[], left: number, right: number) =>
  all.filter((a) => (a.first === left && a.second === right) || (a.first === right && a.second === left));

export type PairState = { tone: "ok" | "warn" | "neutral"; words: string; title: string };

/** The newest answer counts, unless a quote changed since: then the two need another look. */
export function pairState(given: PairAnswer[]): PairState {
  const newest = given[0];
  if (!newest) return { tone: "neutral", words: "Not compared yet", title: "Nobody has answered this for these two statements" };
  if (newest.changed) return { tone: "warn", words: "Check again", title: "A quote changed after the last answer was given" };
  return {
    tone: newest.answer === "agrees" ? "ok" : newest.answer === "conflicts" ? "warn" : "neutral",
    words: answerWords(newest.answer),
    title: `Answered by ${newest.by}`,
  };
}

/** An answer the AI on this computer suggests and nobody has decided on. */
export type Suggested = { id: string; revision: number; first: number; second: number; answer: Answer; note: string };
export type AskState = { state: "off" | "waiting" | "ready" | "none" };

export const suggestedFor = (all: Suggested[], left: number, right: number) =>
  all.find((s) => (s.first === left && s.second === right) || (s.first === right && s.second === left));

/** The first reading loads the model, which can take a while. After this the page stops looking. */
export const SUGGESTION_GIVE_UP_MS = 180_000;
export const pollSuggestion = (asked: AskState | undefined, startedAt: number, now: number): number | false =>
  asked?.state === "waiting" && now - startedAt < SUGGESTION_GIVE_UP_MS ? 2000 : false;
