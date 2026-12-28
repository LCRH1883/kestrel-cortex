import { Button, Input, InputNumber, Select, Switch } from "antd";
import type { AiDestination, AiProfile, AiProfileKind, ReasoningEffort } from "../ai/types";
import { GeminiKeyNote } from "./GeminiKeyNote";

const REASONING_EFFORT_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: "", label: "Provider default" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "max", label: "Max" },
];

const DESTINATION_OPTIONS: { value: AiDestination; label: string }[] = [
  { value: "local_ai", label: "On this computer" },
  { value: "hosted_ai", label: "Online (privileged items are left out)" },
];

const KIND_OPTIONS: { value: AiProfileKind; label: string }[] = [
  { value: "local_ollama", label: "Local Ollama (on this computer)" },
  { value: "hermes_local", label: "Nous Hermes (on this computer)" },
  { value: "openai_compatible", label: "OpenAI-compatible" },
  { value: "openai", label: "OpenAI (online)" },
  { value: "anthropic", label: "Anthropic Claude (online)" },
  { value: "gemini", label: "Google Gemini (online)" },
];

export interface ProfileDraft {
  id: number | null;
  name: string;
  kind: AiProfileKind;
  destination: AiDestination;
  base_url: string;
  model_id: string;
  reasoning_effort: ReasoningEffort;
  api_key_env: string;
  timeout_s: number;
  supports_tools: boolean;
  enabled: boolean;
  is_default: boolean;
}

export function emptyDraft(): ProfileDraft {
  return {
    id: null,
    name: "",
    kind: "local_ollama",
    destination: "local_ai",
    base_url: "http://localhost:11434",
    model_id: "qwen3.5:4b-q4_K_M",
    reasoning_effort: "",
    api_key_env: "",
    timeout_s: 60,
    supports_tools: true,
    enabled: true,
    is_default: false,
  };
}

export function draftFromProfile(p: AiProfile): ProfileDraft {
  return {
    id: p.id,
    name: p.name,
    kind: p.kind,
    destination: p.destination,
    base_url: p.base_url,
    model_id: p.model_id,
    reasoning_effort: p.reasoning_effort ?? "",
    api_key_env: p.api_key_env,
    timeout_s: p.timeout_s,
    supports_tools: p.supports_tools,
    enabled: p.enabled,
    is_default: p.is_default,
  };
}

/** Add or change one AI model. */
export function AiModelForm({ draft, onChange, onSave, onCancel, saving }: {
  draft: ProfileDraft;
  onChange: (next: (prev: ProfileDraft) => ProfileDraft) => void;
  onSave: () => void;
  onCancel: () => void;
  saving: boolean;
}) {
  const set = (change: Partial<ProfileDraft>) => onChange((prev) => ({ ...prev, ...change }));
  function applyKindDefaults(kind: AiProfileKind) {
    onChange((prev) => {
      if (kind === "local_ollama") {
        return {
          ...prev,
          kind,
          destination: "local_ai",
          base_url: "http://localhost:11434",
          model_id: "qwen3.5:4b-q4_K_M",
          api_key_env: "",
        };
      }
      if (kind === "hermes_local") {
        return {
          ...prev,
          kind,
          destination: "local_ai",
          base_url: "http://localhost:8080",
          model_id: "NousResearch/Hermes-3-Llama-3.1-8B",
          api_key_env: "",
        };
      }
      if (kind === "openai") {
        return {
          ...prev,
          kind,
          destination: "hosted_ai",
          base_url: "",
          model_id: "gpt-4.1-mini",
          api_key_env: "OPENAI_API_KEY",
        };
      }
      if (kind === "anthropic") {
        return {
          ...prev,
          kind,
          destination: "hosted_ai",
          base_url: "",
          model_id: "claude-sonnet-4-5",
          api_key_env: "ANTHROPIC_API_KEY",
        };
      }
      if (kind === "gemini") {
        return {
          ...prev,
          kind,
          destination: "hosted_ai",
          base_url: "",
          model_id: "gemini-helium",
          api_key_env: "GEMINI_API_KEY",
        };
      }
      return { ...prev, kind };
    });
  }

  const needsBaseUrl =
    (draft.kind === "local_ollama" || draft.kind === "hermes_local" || draft.kind === "openai_compatible");
  const needsApiKeyEnv =
    (draft.kind === "openai" ||
      draft.kind === "anthropic" ||
      draft.kind === "gemini" ||
      draft.kind === "openai_compatible");

  return (
      <div className="settings-backup-controls set-inset">
        <strong>{draft.id !== null ? `Edit "${draft.name}"` : "New model"}</strong>
        <div>
          <label className="settings-field-label" htmlFor="ai-prof-name">Name</label>
          <Input
            id="ai-prof-name"
            value={draft.name}
            placeholder="Provider profile name"
            onChange={(e) => set({ name: e.target.value })}
          />
        </div>
        <div>
          <label className="settings-field-label" htmlFor="ai-prof-kind">Kind</label>
          <Select
            id="ai-prof-kind"
            value={draft.kind}
            options={KIND_OPTIONS}
            onChange={applyKindDefaults}
          />
        </div>
        {draft.kind === "openai_compatible" && (
          <div>
            <label className="settings-field-label" htmlFor="ai-prof-dest">Destination</label>
            <Select
              id="ai-prof-dest"
              value={draft.destination}
              options={DESTINATION_OPTIONS}
              onChange={(destination) => set({ destination })}
            />
          </div>
        )}
        {needsBaseUrl && (
          <div>
            <label className="settings-field-label" htmlFor="ai-prof-url">Base URL</label>
            <Input
              id="ai-prof-url"
              value={draft.base_url}
              placeholder="http://localhost:11434"
              onChange={(e) => set({ base_url: e.target.value })}
            />
            {(draft.kind === "local_ollama" || draft.destination === "local_ai") && (
              <div className="settings-note">
                Local AI chat must run on this computer: use a localhost, 127.0.0.1 or [::1] address.
              </div>
            )}
          </div>
        )}
        <div>
          <label className="settings-field-label" htmlFor="ai-prof-model">Model ID</label>
          <Input
            id="ai-prof-model"
            value={draft.model_id}
            placeholder="e.g. qwen3.5:4b-q4_K_M or gpt-4.1-mini"
            onChange={(e) => set({ model_id: e.target.value })}
          />
        </div>
        {draft.kind !== "hermes_local" && (
          <div>
            <label className="settings-field-label" htmlFor="ai-prof-reasoning">Default reasoning effort</label>
            <Select
              id="ai-prof-reasoning"
              value={draft.reasoning_effort}
              options={REASONING_EFFORT_OPTIONS}
              onChange={(reasoning_effort) => set({ reasoning_effort })}
            />
          </div>
        )}
        {needsApiKeyEnv && (
          <div>
            <label className="settings-field-label" htmlFor="ai-prof-env">Key name (also the environment variable)</label>
            <Input
              id="ai-prof-env"
              value={draft.api_key_env}
              placeholder="OPENAI_API_KEY (a name only, never the key itself)"
              onChange={(e) => set({ api_key_env: e.target.value })}
            />
            <div className="settings-note">
              Save this model, then add the key itself with its Add key button. Models with the same key name share one
              key.
            </div>
            {draft.kind === "gemini" && <GeminiKeyNote />}
          </div>
        )}
        <label className="settings-control-row">
          <span>Timeout (seconds)</span>
          <InputNumber
            min={5}
            max={600}
            value={draft.timeout_s}
            onChange={(v) => set({ timeout_s: typeof v === "number" ? v : 60 })}
          />
        </label>
        <label className="settings-control-row">
          <span>Tool calling</span>
          <Switch
            checked={draft.supports_tools}
            onChange={(checked) => set({ supports_tools: checked })}
          />
        </label>
        <label className="settings-control-row">
          <span>Enabled</span>
          <Switch checked={draft.enabled} onChange={(checked) => set({ enabled: checked })} />
        </label>
        <label className="settings-control-row">
          <span>Use as the default model</span>
          <Switch checked={draft.is_default} onChange={(checked) => set({ is_default: checked })} />
        </label>
        <div className="settings-actions">
          <Button
            type="primary"
            loading={saving}
            disabled={!draft.name.trim() || !draft.model_id.trim()}
            onClick={onSave}
          >
            {draft.id !== null ? "Save changes" : "Add model"}
          </Button>
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </div>
  );
}
