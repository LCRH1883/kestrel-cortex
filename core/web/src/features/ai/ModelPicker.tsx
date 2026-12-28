import { Button, Input, Popover, Select, Switch } from "antd";
import { useEffect, useState } from "react";
import { AiIcon, DownOutlined } from "@caseorg/ui/icons";
import { fastModeAvailable, reasoningEffortLabel, saveModelChoice } from "./modelChoices";
import type { ReasoningEffort } from "./types";
import "./modelPicker.css";

const CUSTOM_MODEL = "__custom__";

export interface ModelChoice {
  modelId: string;
  reasoningEffort: ReasoningEffort;
  fastMode: boolean;
}

export interface ModelPickerProps {
  /** Where the choice is remembered, e.g. "agent:claude"; empty when nothing is chosen. */
  scope: string;
  /** The service kind or agent id, for the known lists. */
  kind: string;
  /** The chosen service or agent, in the button's words. */
  name: string;
  services: { value: string | number; label: string; state: string }[];
  service: string | number | undefined;
  onService: (value: string | number) => void;
  models: string[];
  /** The service's own model, used when none is chosen here. */
  defaultModel?: string;
  efforts: ReasoningEffort[];
  defaultEffort?: ReasoningEffort | string;
  supportsReasoning: boolean;
  fast?: { supports_fast?: boolean; fast_models?: string[]; fast_label?: string };
  value: ModelChoice;
  onChange: (next: ModelChoice) => void;
  /** Whether it can be used now, in words: "Connected", "Sign in first". */
  state: string;
  /** Nothing is set up. */
  empty?: boolean;
  disabled?: boolean;
  size?: "small" | "middle";
}

/**
 * The AI settings button and its small form: service, model, reasoning and, where there is one, fast mode. The button
 * says the model in words. Used through AiModelSelector.
 */
export function ModelPicker(p: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const [custom, setCustom] = useState(false);
  useEffect(() => setCustom(false), [p.scope]);

  const { value } = p;
  const typed = value.modelId.trim();
  const fastFor = (model: string) => fastModeAvailable(p.kind, model.trim() || p.defaultModel || "", p.fast);
  const fast = fastFor(value.modelId);
  const fastOn = fast.supported && value.fastMode;
  const showCustom = custom || (!!typed && !p.models.includes(typed));
  const effort = value.reasoningEffort || p.defaultEffort || "";
  const words = p.empty
    ? ["No AI connected"]
    : [
        p.name,
        typed || p.defaultModel || "Default model",
        p.supportsReasoning && effort ? reasoningEffortLabel(effort) : "",
        fastOn ? "Fast" : "",
      ].filter(Boolean);

  const set = (next: Partial<ModelChoice>) => {
    const all = { ...value, fastMode: fastOn, ...next };
    if (next.modelId !== undefined) all.fastMode = fastFor(next.modelId).supported && value.fastMode;
    if (p.scope) saveModelChoice(p.scope, all.modelId, all.reasoningEffort, all.fastMode);
    p.onChange(all);
  };
  const pickModel = (model: string) => {
    setCustom(model === CUSTOM_MODEL);
    if (model !== CUSTOM_MODEL) set({ modelId: model });
  };

  const form = (
    <div className="mpick">
      <label className="mpick-field">
        <span>Service</span>
        <Select
          aria-label="Provider"
          value={p.service}
          placeholder="No AI service is turned on"
          disabled={p.services.length === 0}
          onChange={p.onService}
          options={p.services.map((s) => ({
            value: s.value,
            label: <span className="mpick-option"><span>{s.label}</span><span className="mpick-quiet">{s.state}</span></span>,
          }))}
        />
      </label>
      <label className="mpick-field">
        <span>Model</span>
        <Select
          aria-label="Model"
          disabled={p.empty}
          value={showCustom ? CUSTOM_MODEL : typed}
          onChange={pickModel}
          options={[
            { value: "", label: p.defaultModel ? `Default (${p.defaultModel})` : "Default model" },
            ...p.models.map((m) => ({ value: m, label: m })),
            { value: CUSTOM_MODEL, label: "Custom model…" },
          ]}
        />
      </label>
      {showCustom && (
        <Input
          aria-label="Model ID"
          disabled={p.empty}
          value={value.modelId}
          onChange={(e) => set({ modelId: e.target.value })}
          placeholder="Enter model ID"
          allowClear
        />
      )}
      {p.supportsReasoning && (
        <label className="mpick-field">
          <span>Reasoning</span>
          <Select
            aria-label="Reasoning"
            disabled={p.empty}
            value={value.reasoningEffort}
            onChange={(e: ReasoningEffort) => set({ reasoningEffort: e })}
            options={[
              { value: "", label: p.defaultEffort ? `Default (${reasoningEffortLabel(p.defaultEffort)})` : "Default" },
              ...p.efforts.map((e) => ({ value: e, label: reasoningEffortLabel(e) })),
            ]}
          />
        </label>
      )}
      {fast.supported && (
        <label className="mpick-fast">
          <span>Fast mode<span className="mpick-quiet">{fast.label}</span></span>
          <Switch size="small" aria-label="Fast mode" disabled={p.empty} checked={fastOn} onChange={(on) => set({ fastMode: on })} />
        </label>
      )}
      <div className="mpick-foot">
        <span className="mpick-quiet">{p.state}</span>
        <Button type="link" size="small" disabled={p.empty}
          onClick={() => { setCustom(false); set({ modelId: "", reasoningEffort: "", fastMode: false }); }}>
          Use default
        </Button>
      </div>
    </div>
  );

  return (
    <Popover content={form} trigger="click" open={open} onOpenChange={setOpen} placement="bottomLeft" destroyOnHidden={false}>
      <Button
        type="text"
        size={p.size}
        disabled={p.disabled || p.empty}
        className="mpick-button"
        icon={<AiIcon aria-hidden />}
        title={words.join(" · ")}
        aria-label={`AI settings: ${words.join(", ")}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        data-testid="ai-model-selector"
      >
        <span className="mpick-words">{p.empty ? words[0] : words.slice(1).join(" · ")}</span>
        <DownOutlined aria-hidden />
      </Button>
    </Popover>
  );
}
