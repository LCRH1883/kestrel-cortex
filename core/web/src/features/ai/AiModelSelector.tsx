import { useQuery } from "@tanstack/react-query";
import { Input, Popover, Select, Switch, Tag, Tooltip } from "antd";
import { useEffect, useMemo, useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { AgentRegistryEntry, AiProfile, ManagedAgentId, ReasoningEffort } from "./types";
import "./ai.css";

const CUSTOM_MODEL_SENTINEL = "__custom__";

const EFFORT_LABELS: Record<ReasoningEffort, string> = {
  "": "Default",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "XHigh",
  max: "Max",
};

const FALLBACK_MODELS: Record<string, string[]> = {
  codex: ["gpt-5.3-codex", "gpt-5.4", "gpt-5.2-codex", "gpt-5.1-codex-mini", "o3", "o4-mini"],
  claude: ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5", "opus", "sonnet", "haiku"],
  gemini: ["gemini-2.5-pro", "gemini-2.5-flash"],
  openai: ["gpt-5.4", "gpt-5.3-codex", "gpt-4.1", "gpt-4.1-mini", "o3", "o4-mini"],
  anthropic: ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5"],
};

const FALLBACK_EFFORTS: Record<string, ReasoningEffort[]> = {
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

const PROVIDER_ACCENT: Record<string, string> = {
  codex: "#10b981",
  claude: "#d97706",
  gemini: "#3b82f6",
  openai: "#0ea5e9",
  anthropic: "#ea580c",
  local_ollama: "#8b5cf6",
  openai_compatible: "#6366f1",
  hermes_local: "#14b8a6",
};

export interface ProfilePickerValue {
  profileId: number | null;
  modelId: string;
  reasoningEffort: ReasoningEffort;
  fastMode?: boolean;
}

export interface AgentPickerValue {
  agentId: ManagedAgentId;
  modelId: string;
  reasoningEffort: ReasoningEffort;
  fastMode?: boolean;
}

export interface ProfileModelSelectorProps {
  mode: "profile";
  profiles?: AiProfile[];
  value: ProfilePickerValue;
  onChange: (next: ProfilePickerValue) => void;
  disabled?: boolean;
  size?: "small" | "middle";
}

export interface AgentModelSelectorProps {
  mode: "agent";
  agents: AgentRegistryEntry[];
  value: AgentPickerValue;
  onChange: (next: AgentPickerValue) => void;
  disabled?: boolean;
  size?: "small" | "middle";
}

export type AiModelSelectorProps = ProfileModelSelectorProps | AgentModelSelectorProps;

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

function saveModelChoice(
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

function fastModeAvailable(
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

function AiSparkleIcon({ color }: { color: string }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
      <path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15z" />
    </svg>
  );
}

/**
 * Compact clickable AI icon button that opens a simple stacked dropdown menu for:
 * Provider, Model (scoped to provider + custom option), Reasoning, and Fast mode (when supported).
 */
export function AiModelSelector(props: AiModelSelectorProps) {
  const [open, setOpen] = useState(false);
  const [customMode, setCustomMode] = useState(false);

  const profilesQuery = useQuery({
    queryKey: ["ai", "profiles"],
    queryFn: () => api<AiProfile[]>("ai/profiles"),
    enabled: props.mode === "profile" && props.profiles === undefined,
  });

  const enabledProfiles = useMemo(() => {
    if (props.mode !== "profile") return [];
    const list = props.profiles ?? profilesQuery.data ?? [];
    return list.filter((p) => p.enabled);
  }, [props.mode, props.mode === "profile" ? props.profiles : null, profilesQuery.data]);

  const activeProviderKey =
    props.mode === "agent"
      ? props.value.agentId
      : String(props.value.profileId ?? enabledProfiles[0]?.id ?? "");

  // Reset custom-model toggle whenever the provider switches
  useEffect(() => {
    setCustomMode(false);
  }, [activeProviderKey]);

  if (props.mode === "agent") {
    const { agents, value, onChange, disabled, size = "middle" } = props;
    const selected = agents.find((a) => a.id === value.agentId) ?? agents[0];
    const presetModels = selected?.models?.length
      ? selected.models
      : (FALLBACK_MODELS[selected?.id ?? ""] ?? []);
    const efforts: ReasoningEffort[] = selected?.reasoning_efforts?.length
      ? selected.reasoning_efforts
      : (FALLBACK_EFFORTS[selected?.id ?? ""] ?? []);
    const supportsReasoning = selected?.supports_reasoning ?? efforts.length > 0;
    const fastMeta = fastModeAvailable(selected?.id ?? "", value.modelId, selected);
    const fastActive = fastMeta.supported && Boolean(value.fastMode);
    const isCustomValue = Boolean(value.modelId.trim()) && !presetModels.includes(value.modelId.trim());
    const showCustomInput = customMode || isCustomValue;

    const handleAgentChange = (agentId: ManagedAgentId) => {
      const saved = loadSavedModelChoice(`agent:${agentId}`);
      setCustomMode(false);
      onChange({
        agentId,
        modelId: saved?.modelId ?? "",
        reasoningEffort: saved?.reasoningEffort ?? "",
        fastMode: saved?.fastMode ?? false,
      });
    };

    const handleModelSelect = (nextVal: string) => {
      if (nextVal === CUSTOM_MODEL_SENTINEL) {
        setCustomMode(true);
        return;
      }
      setCustomMode(false);
      const nextFastAllowed = fastModeAvailable(selected?.id ?? "", nextVal, selected).supported;
      const nextFast = nextFastAllowed ? Boolean(value.fastMode) : false;
      saveModelChoice(`agent:${value.agentId}`, nextVal, value.reasoningEffort, nextFast);
      onChange({ ...value, modelId: nextVal, fastMode: nextFast });
    };

    const handleCustomModelInput = (nextVal: string) => {
      const nextFastAllowed = fastModeAvailable(selected?.id ?? "", nextVal, selected).supported;
      const nextFast = nextFastAllowed ? Boolean(value.fastMode) : false;
      saveModelChoice(`agent:${value.agentId}`, nextVal, value.reasoningEffort, nextFast);
      onChange({ ...value, modelId: nextVal, fastMode: nextFast });
    };

    const handleEffortChange = (effort: ReasoningEffort) => {
      saveModelChoice(`agent:${value.agentId}`, value.modelId, effort, fastActive);
      onChange({ ...value, reasoningEffort: effort, fastMode: fastActive });
    };

    const handleFastChange = (checked: boolean) => {
      saveModelChoice(`agent:${value.agentId}`, value.modelId, value.reasoningEffort, checked);
      onChange({ ...value, fastMode: checked });
    };

    const handleReset = () => {
      setCustomMode(false);
      saveModelChoice(`agent:${value.agentId}`, "", "", false);
      onChange({ agentId: value.agentId, modelId: "", reasoningEffort: "", fastMode: false });
    };

    const ready = Boolean(
      selected?.available && (selected?.auth?.signed_in || selected?.has_api_key || selected?.api_key_present),
    );
    const accentColor = PROVIDER_ACCENT[selected?.id ?? ""] ?? "currentColor";
    const tooltipParts = [
      selected?.display_name ?? value.agentId,
      value.modelId.trim() || "Default model",
      supportsReasoning && value.reasoningEffort ? reasoningEffortLabel(value.reasoningEffort) : "",
      fastActive ? "Fast" : "",
    ].filter(Boolean);

    const modelSelectValue = showCustomInput ? CUSTOM_MODEL_SENTINEL : value.modelId.trim();

    const content = (
      <div className="ai-picker-popover">
        <div className="ai-picker-head">
          <span className="ai-picker-title">AI Settings</span>
          <span className="ai-picker-kind">CLI</span>
        </div>

        <div className="ai-picker-field">
          <label className="ai-picker-label">Provider</label>
          <Select
            size="small"
            style={{ width: "100%" }}
            value={value.agentId}
            onChange={(v) => handleAgentChange(v as ManagedAgentId)}
            options={agents.map((a) => {
              const isReady = a.available && (a.auth?.signed_in || a.has_api_key || a.api_key_present);
              return {
                value: a.id,
                label: (
                  <span className="ai-picker-option">
                    <span>{a.display_name}</span>
                    <Tag color={isReady ? "green" : a.available ? "gold" : "default"} style={{ marginInlineEnd: 0 }}>
                      {isReady ? "Connected" : a.available ? "Sign in" : "Not installed"}
                    </Tag>
                  </span>
                ),
              };
            })}
          />
        </div>

        <div className="ai-picker-field">
          <label className="ai-picker-label">Model</label>
          <Select
            size="small"
            style={{ width: "100%" }}
            value={modelSelectValue}
            onChange={handleModelSelect}
            options={[
              { value: "", label: "Default model" },
              ...presetModels.map((m) => ({ value: m, label: m })),
              { value: CUSTOM_MODEL_SENTINEL, label: "Custom model…" },
            ]}
          />
          {showCustomInput && (
            <Input
              size="small"
              value={value.modelId}
              onChange={(e) => handleCustomModelInput(e.target.value)}
              placeholder="Enter model ID"
              allowClear
            />
          )}
        </div>

        {supportsReasoning && (
          <div className="ai-picker-field">
            <label className="ai-picker-label">Reasoning</label>
            <Select
              size="small"
              style={{ width: "100%" }}
              value={value.reasoningEffort}
              onChange={(v) => handleEffortChange(v as ReasoningEffort)}
              options={[
                { value: "", label: "Default" },
                ...efforts.map((e) => ({ value: e, label: EFFORT_LABELS[e] ?? e })),
              ]}
            />
          </div>
        )}

        {fastMeta.supported && (
          <div className="ai-picker-fast">
            <div className="ai-picker-fast-meta">
              <span className="ai-picker-fast-title">Fast mode</span>
              <span className="ai-picker-fast-sub">{fastMeta.label}</span>
            </div>
            <Switch size="small" checked={fastActive} onChange={handleFastChange} />
          </div>
        )}

        <div className="ai-picker-footer">
          <span>{ready ? "Connected" : selected?.available ? "Sign in required" : "Not installed"}</span>
          <button type="button" className="ai-picker-reset" onClick={handleReset}>
            Use default
          </button>
        </div>
      </div>
    );

    return (
      <Popover
        content={content}
        trigger="click"
        open={open}
        onOpenChange={setOpen}
        placement="bottomLeft"
        destroyOnHidden={false}
      >
        <Tooltip title={tooltipParts.join(" · ")}>
          <button
            type="button"
            disabled={disabled}
            aria-label={`AI settings: ${tooltipParts.join(", ")}`}
            aria-haspopup="dialog"
            aria-expanded={open}
            className={`ai-icon-trigger ai-icon-trigger-${size}`}
            data-testid="ai-model-selector"
          >
            <AiSparkleIcon color={accentColor} />
            <span
              className={`ai-icon-dot ${fastActive ? "ai-icon-dot-fast" : ready ? "ai-icon-dot-ok" : "ai-icon-dot-off"}`}
              aria-hidden="true"
            />
          </button>
        </Tooltip>
      </Popover>
    );
  }

  // Profile mode
  const { value, onChange, disabled, size = "middle" } = props;
  const selected =
    enabledProfiles.find((p) => p.id === value.profileId) ??
    enabledProfiles.find((p) => p.is_default) ??
    enabledProfiles[0] ??
    null;

  const baseModels = selected?.models?.length ? selected.models : (FALLBACK_MODELS[selected?.kind ?? ""] ?? []);
  const presetModels = useMemo(() => {
    const out: string[] = [];
    if (selected?.model_id) out.push(selected.model_id);
    for (const m of baseModels) {
      if (!out.includes(m)) out.push(m);
    }
    return out;
  }, [selected?.model_id, baseModels]);

  const efforts: ReasoningEffort[] = selected?.reasoning_efforts?.length
    ? selected.reasoning_efforts
    : (FALLBACK_EFFORTS[selected?.kind ?? ""] ?? []);
  const supportsReasoning = selected?.supports_reasoning ?? efforts.length > 0;

  const effectiveModel = value.modelId.trim() || selected?.model_id || "";
  const effectiveEffort = value.reasoningEffort || selected?.reasoning_effort || "";
  const fastMeta = fastModeAvailable(selected?.kind ?? "", effectiveModel, selected ?? undefined);
  const fastActive = fastMeta.supported && Boolean(value.fastMode);
  const isCustomValue = Boolean(value.modelId.trim()) && !presetModels.includes(value.modelId.trim());
  const showCustomInput = customMode || isCustomValue;

  const handleProfileChange = (profileId: number) => {
    const nextProfile = enabledProfiles.find((p) => p.id === profileId);
    const saved = loadSavedModelChoice(`profile:${profileId}`);
    setCustomMode(false);
    onChange({
      profileId,
      modelId: saved?.modelId ?? "",
      reasoningEffort: saved?.reasoningEffort ?? (nextProfile?.reasoning_effort ?? ""),
      fastMode: saved?.fastMode ?? false,
    });
  };

  const handleModelSelect = (nextVal: string) => {
    if (nextVal === CUSTOM_MODEL_SENTINEL) {
      setCustomMode(true);
      return;
    }
    setCustomMode(false);
    const nextEffModel = nextVal || selected?.model_id || "";
    const nextFastAllowed = fastModeAvailable(selected?.kind ?? "", nextEffModel, selected ?? undefined).supported;
    const nextFast = nextFastAllowed ? Boolean(value.fastMode) : false;
    if (selected) saveModelChoice(`profile:${selected.id}`, nextVal, value.reasoningEffort, nextFast);
    onChange({ ...value, profileId: selected?.id ?? value.profileId, modelId: nextVal, fastMode: nextFast });
  };

  const handleCustomModelInput = (nextVal: string) => {
    const nextEffModel = nextVal.trim() || selected?.model_id || "";
    const nextFastAllowed = fastModeAvailable(selected?.kind ?? "", nextEffModel, selected ?? undefined).supported;
    const nextFast = nextFastAllowed ? Boolean(value.fastMode) : false;
    if (selected) saveModelChoice(`profile:${selected.id}`, nextVal, value.reasoningEffort, nextFast);
    onChange({ ...value, profileId: selected?.id ?? value.profileId, modelId: nextVal, fastMode: nextFast });
  };

  const handleEffortChange = (effort: ReasoningEffort) => {
    if (selected) saveModelChoice(`profile:${selected.id}`, value.modelId, effort, fastActive);
    onChange({
      ...value,
      profileId: selected?.id ?? value.profileId,
      reasoningEffort: effort,
      fastMode: fastActive,
    });
  };

  const handleFastChange = (checked: boolean) => {
    if (selected) saveModelChoice(`profile:${selected.id}`, value.modelId, value.reasoningEffort, checked);
    onChange({ ...value, profileId: selected?.id ?? value.profileId, fastMode: checked });
  };

  const handleReset = () => {
    setCustomMode(false);
    if (selected) saveModelChoice(`profile:${selected.id}`, "", "", false);
    onChange({
      profileId: selected?.id ?? value.profileId,
      modelId: "",
      reasoningEffort: "",
      fastMode: false,
    });
  };

  const accentColor = selected ? (PROVIDER_ACCENT[selected.kind] ?? "currentColor") : "#8c8c8c";
  const tooltipParts = selected
    ? [
        selected.name,
        effectiveModel || "Default model",
        supportsReasoning && effectiveEffort ? reasoningEffortLabel(effectiveEffort) : "",
        fastActive ? "Fast" : "",
      ].filter(Boolean)
    : ["No AI connected"];

  const modelSelectValue = showCustomInput ? CUSTOM_MODEL_SENTINEL : value.modelId.trim();

  const content = (
    <div className="ai-picker-popover">
      <div className="ai-picker-head">
        <span className="ai-picker-title">AI Settings</span>
        <span className="ai-picker-kind">
          {selected ? (selected.destination === "local_ai" ? "Local" : "Hosted") : "None"}
        </span>
      </div>

      <div className="ai-picker-field">
        <label className="ai-picker-label">Provider</label>
        <Select
          size="small"
          style={{ width: "100%" }}
          value={selected?.id}
          placeholder="No enabled AI profiles"
          disabled={enabledProfiles.length === 0}
          onChange={(v) => handleProfileChange(Number(v))}
          options={enabledProfiles.map((p) => ({
            value: p.id,
            label: (
              <span className="ai-picker-option">
                <span>{p.name}</span>
                <Tag color={p.destination === "local_ai" ? "green" : "gold"} style={{ marginInlineEnd: 0 }}>
                  {p.destination === "local_ai" ? "Local" : "Hosted"}
                </Tag>
              </span>
            ),
          }))}
        />
      </div>

      <div className="ai-picker-field">
        <label className="ai-picker-label">Model</label>
        <Select
          size="small"
          style={{ width: "100%" }}
          disabled={!selected}
          value={modelSelectValue}
          onChange={handleModelSelect}
          options={[
            {
              value: "",
              label: selected?.model_id ? `Default (${selected.model_id})` : "Default model",
            },
            ...presetModels.map((m) => ({ value: m, label: m })),
            { value: CUSTOM_MODEL_SENTINEL, label: "Custom model…" },
          ]}
        />
        {showCustomInput && (
          <Input
            size="small"
            disabled={!selected}
            value={value.modelId}
            onChange={(e) => handleCustomModelInput(e.target.value)}
            placeholder="Enter model ID"
            allowClear
          />
        )}
      </div>

      {supportsReasoning && (
        <div className="ai-picker-field">
          <label className="ai-picker-label">Reasoning</label>
          <Select
            size="small"
            style={{ width: "100%" }}
            disabled={!selected}
            value={value.reasoningEffort}
            onChange={(v) => handleEffortChange(v as ReasoningEffort)}
            options={[
              {
                value: "",
                label: selected?.reasoning_effort
                  ? `Default (${reasoningEffortLabel(selected.reasoning_effort)})`
                  : "Default",
              },
              ...efforts.map((e) => ({ value: e, label: EFFORT_LABELS[e] ?? e })),
            ]}
          />
        </div>
      )}

      {fastMeta.supported && (
        <div className="ai-picker-fast">
          <div className="ai-picker-fast-meta">
            <span className="ai-picker-fast-title">Fast mode</span>
            <span className="ai-picker-fast-sub">{fastMeta.label}</span>
          </div>
          <Switch size="small" disabled={!selected} checked={fastActive} onChange={handleFastChange} />
        </div>
      )}

      <div className="ai-picker-footer">
        <span>
          {selected
            ? selected.destination === "local_ai"
              ? "Local AI"
              : selected.has_api_key
                ? "API key configured"
                : "API key missing"
            : "No AI configured"}
        </span>
        <button type="button" className="ai-picker-reset" onClick={handleReset} disabled={!selected}>
          Use default
        </button>
      </div>
    </div>
  );

  return (
    <Popover
      content={content}
      trigger="click"
      open={open}
      onOpenChange={setOpen}
      placement="bottomLeft"
      destroyOnHidden={false}
    >
      <Tooltip title={tooltipParts.join(" · ")}>
        <button
          type="button"
          disabled={disabled || enabledProfiles.length === 0}
          aria-label={`AI settings: ${tooltipParts.join(", ")}`}
          aria-haspopup="dialog"
          aria-expanded={open}
          className={`ai-icon-trigger ai-icon-trigger-${size}`}
          data-testid="ai-model-selector"
        >
          <AiSparkleIcon color={accentColor} />
          <span
            className={`ai-icon-dot ${fastActive ? "ai-icon-dot-fast" : selected ? "ai-icon-dot-ok" : "ai-icon-dot-off"}`}
            aria-hidden="true"
          />
        </button>
      </Tooltip>
    </Popover>
  );
}
