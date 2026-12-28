/**
 * What the AI settings button (AiModelSelector.tsx) offers for a service or an agent: its models, reasoning efforts and
 * fast mode, and the choice last made for it, kept in this browser. Falls back to known lists when the server sends none.
 */
import type { ReasoningEffort } from "./types.ts";

export const EFFORT_LABELS: Record<ReasoningEffort, string> = {
  "": "Default",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra high",
  max: "Max",
};

export const FALLBACK_MODELS: Record<string, string[]> = {
  codex: ["gpt-5.3-codex", "gpt-5.4", "gpt-5.2-codex", "gpt-5.1-codex-mini", "o3", "o4-mini"],
  claude: ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5", "opus", "sonnet", "haiku"],
  gemini: ["gemini-helium", "gemini-3.8-flash", "gemini-3.5-flash-lite"],
  openai: ["gpt-5.4", "gpt-5.3-codex", "gpt-4.1", "gpt-4.1-mini", "o3", "o4-mini"],
  anthropic: ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5"],
};

export const FALLBACK_EFFORTS: Record<string, ReasoningEffort[]> = {
  codex: ["low", "medium", "high", "xhigh"],
  claude: ["low", "medium", "high", "max"],
  openai: ["low", "medium", "high"],
  anthropic: ["low", "medium", "high", "max"],
  openai_compatible: ["low", "medium", "high"],
  local_ollama: ["low", "medium", "high"],
};

const FALLBACK_FAST: Record<string, { supported: boolean; models: string[]; label: string }> = {
  codex: { supported: true, models: [], label: "Codex fast service tier" },
  claude: { supported: true, models: ["claude-opus-4-6", "opus"], label: "Claude fast mode (Opus)" },
  openai: { supported: true, models: [], label: "Priority / fast service tier" },
};

function storageKey(scope: string): string {
  return `cortex.ai.picker.${scope}`;
}

export function loadSavedModelChoice(
  scope: string,
): { modelId: string; reasoningEffort: ReasoningEffort; fastMode: boolean } | null {
  try {
    const raw = window.localStorage.getItem(storageKey(scope));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as {
      modelId?: string;
      reasoningEffort?: ReasoningEffort;
      fastMode?: boolean;
    };
    return {
      modelId: typeof parsed.modelId === "string" ? parsed.modelId : "",
      reasoningEffort: (parsed.reasoningEffort ?? "") as ReasoningEffort,
      fastMode: Boolean(parsed.fastMode),
    };
  } catch {
    return null;
  }
}

export function saveModelChoice(
  scope: string,
  modelId: string,
  reasoningEffort: ReasoningEffort,
  fastMode: boolean,
): void {
  try {
    window.localStorage.setItem(storageKey(scope), JSON.stringify({ modelId, reasoningEffort, fastMode }));
  } catch {
    // Ignore storage errors (private mode / SSR / tests)
  }
}

export function reasoningEffortLabel(effort: ReasoningEffort | string | undefined): string {
  if (!effort) return "";
  return EFFORT_LABELS[effort as ReasoningEffort] ?? effort;
}

export function fastModeAvailable(
  kindOrAgent: string,
  modelId: string,
  meta?: { supports_fast?: boolean; fast_models?: string[]; fast_label?: string },
): { supported: boolean; label: string } {
  const fallback = FALLBACK_FAST[kindOrAgent];
  const supported = meta?.supports_fast ?? fallback?.supported ?? false;
  if (!supported) return { supported: false, label: "" };
  const allowedModels = meta?.fast_models !== undefined ? meta.fast_models : (fallback?.models ?? []);
  const label = meta?.fast_label || fallback?.label || "Faster response tier";
  if (allowedModels.length === 0) return { supported: true, label };
  const clean = modelId.trim().toLowerCase();
  if (!clean) return { supported: false, label };
  const matches = allowedModels.some((m) => clean === m.toLowerCase() || clean.includes(m.toLowerCase()));
  return { supported: matches, label };
}
