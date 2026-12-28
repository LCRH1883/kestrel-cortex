/**
 * The AI view's "More options" for a question (AskOptions.tsx): which model, reasoning effort and fast mode the
 * chosen AI service offers, the choice in words while the options are folded away, and the body sent with the
 * question. The service's own catalogue comes with each profile (ai/profiles: models, reasoning_efforts,
 * supports_fast, fast_models), the same lists the backend checks. Pure, so it can be tested without a browser.
 */
import type { AiProfile, ReasoningEffort } from "./types";

/** What the user picked; empty strings and false mean "use the service's default". */
export interface AskChoice {
  modelId: string;
  effort: ReasoningEffort;
  fast: boolean;
}

export const NO_CHOICE: AskChoice = { modelId: "", effort: "", fast: false };

type ProfileLike = Pick<
  AiProfile,
  "model_id" | "reasoning_effort" | "models" | "supports_reasoning" | "reasoning_efforts" | "supports_fast" | "fast_models" | "fast_label"
>;

export const EFFORT_WORDS: Record<Exclude<ReasoningEffort, "">, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra high",
  max: "Maximum",
};

const effortWord = (e: string) => EFFORT_WORDS[e as keyof typeof EFFORT_WORDS] ?? e;

/** The models to offer besides the default: the service's catalogue without its own default model. */
export function modelChoices(p: ProfileLike): string[] {
  const out: string[] = [];
  for (const m of p.models ?? []) if (m && m !== p.model_id && !out.includes(m)) out.push(m);
  return out;
}

/** The reasoning efforts the service supports (none when it has no reasoning setting). */
export function effortChoices(p: ProfileLike): ReasoningEffort[] {
  if (p.supports_reasoning === false) return [];
  return (p.reasoning_efforts ?? []).filter((e) => e !== "");
}

/** Whether fast mode can be used with this model (the backend's supports_fast_mode rule). */
export function fastAllowed(p: ProfileLike, modelId: string): boolean {
  if (!p.supports_fast) return false;
  const only = p.fast_models ?? [];
  if (only.length === 0) return true;
  const model = (modelId.trim() || p.model_id || "").toLowerCase();
  if (!model) return false;
  return only.some((m) => model === m.toLowerCase() || model.includes(m.toLowerCase()));
}

/** Whether the service offers anything to choose at all (otherwise "More options" is not shown). */
export const hasOptions = (p: ProfileLike) =>
  modelChoices(p).length > 0 || effortChoices(p).length > 0 || !!p.supports_fast;

/** Drop any part of a choice the service does not offer (e.g. after switching service or model). */
export function cleanChoice(p: ProfileLike, c: AskChoice): AskChoice {
  const modelId = modelChoices(p).includes(c.modelId) ? c.modelId : "";
  const effort = effortChoices(p).includes(c.effort) ? c.effort : "";
  return { modelId, effort, fast: c.fast && fastAllowed(p, modelId) };
}

/** The choice in words while folded away: "Model: gpt-5.4 (default) · Effort: medium (default)". */
export function choiceSummary(p: ProfileLike, c: AskChoice): string {
  const clean = cleanChoice(p, c);
  const parts: string[] = [];
  const model = clean.modelId || p.model_id;
  parts.push(`Model: ${model ? `${model}${clean.modelId ? "" : " (default)"}` : "default"}`);
  if (effortChoices(p).length) {
    const effort = clean.effort || p.reasoning_effort || "";
    parts.push(`Effort: ${effort ? `${effortWord(effort).toLowerCase()}${clean.effort ? "" : " (default)"}` : "default"}`);
  }
  if (clean.fast) parts.push("Fast mode on");
  return parts.join(" · ");
}

/** The body of a new question: model, effort and fast mode are sent only when set. */
export function askBody(
  question: string,
  p: (ProfileLike & { id: number }) | null,
  labels: string[],
  c: AskChoice = NO_CHOICE,
): Record<string, unknown> {
  const body: Record<string, unknown> = { question: question.trim(), profile_id: p?.id ?? null, labels };
  if (!p) return body;
  const clean = cleanChoice(p, c);
  if (clean.modelId) body.model_id = clean.modelId;
  if (clean.effort) body.reasoning_effort = clean.effort;
  if (clean.fast) body.fast_mode = true;
  return body;
}

/** The model an answer came from, for its meta line: "gpt-5.4", "gpt-5.4, high effort, fast mode". */
export function answerModelWords(q: { model_id?: string; reasoning_effort?: ReasoningEffort; fast_mode?: boolean }): string {
  if (!q.model_id) return "";
  const parts = [q.model_id];
  if (q.reasoning_effort) parts.push(`${effortWord(q.reasoning_effort).toLowerCase()} effort`);
  if (q.fast_mode) parts.push("fast mode");
  return parts.join(", ");
}
