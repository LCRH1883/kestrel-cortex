import { DownOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Select, Switch } from "antd";
import { useId, useState } from "react";
import { type AskChoice, choiceSummary, cleanChoice, EFFORT_WORDS, effortChoices, fastAllowed, hasOptions, modelChoices } from "./askChoice";
import type { AiProfile, ReasoningEffort } from "./types";

/**
 * "More options" under the AI view's question box: the model, reasoning effort and fast mode for this question,
 * offering only what the chosen AI service supports. Folded away by default, showing the current choice in words.
 */
export function AskOptions({ profile, value, onChange }: { profile: AiProfile; value: AskChoice; onChange: (c: AskChoice) => void }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!hasOptions(profile)) return null;
  const c = cleanChoice(profile, value);
  const models = modelChoices(profile);
  const efforts = effortChoices(profile);
  const canFast = fastAllowed(profile, c.modelId);
  const set = (next: Partial<AskChoice>) => onChange(cleanChoice(profile, { ...c, ...next }));
  return (
    <div className="ait-opts">
      <button type="button" className="ait-opts-toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
        <span>More options
        {!open && <span className="ait-opts-summary"> · {choiceSummary(profile, c)}</span>}</span>
      </button>
      {open && (
        <div id={id} className="ait-opts-body">
          {(models.length > 0 || profile.model_id) && (
            <label className="ait-opts-field">
              <span>Model</span>
              <Select
                value={c.modelId}
                onChange={(modelId: string) => set({ modelId })}
                disabled={models.length === 0}
                popupMatchSelectWidth={false}
                options={[
                  { value: "", label: profile.model_id ? `Default (${profile.model_id})` : "Default" },
                  ...models.map((m) => ({ value: m, label: m })),
                ]}
              />
            </label>
          )}
          {efforts.length > 0 && (
            <label className="ait-opts-field">
              <span>Reasoning effort</span>
              <Select
                value={c.effort}
                onChange={(effort: ReasoningEffort) => set({ effort })}
                popupMatchSelectWidth={false}
                options={[
                  {
                    value: "",
                    label: profile.reasoning_effort
                      ? `Default (${EFFORT_WORDS[profile.reasoning_effort as keyof typeof EFFORT_WORDS] ?? profile.reasoning_effort})`
                      : "Default",
                  },
                  ...efforts.map((e) => ({ value: e, label: EFFORT_WORDS[e as keyof typeof EFFORT_WORDS] ?? e })),
                ]}
              />
            </label>
          )}
          {profile.supports_fast && (
            <label className="ait-opts-field">
              <span>Fast mode</span>
              <Switch size="small" checked={c.fast} disabled={!canFast} onChange={(fast) => set({ fast })} />
              <span className="ait-opts-sub">
                {canFast ? `${c.fast ? "On" : "Off"}${profile.fast_label ? ` · ${profile.fast_label}` : ""}` : "Not available for this model"}
              </span>
            </label>
          )}
        </div>
      )}
    </div>
  );
}
