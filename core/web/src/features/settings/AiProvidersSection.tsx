import {
  CheckCircleFilled,
  DeleteOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  PlusOutlined,
  StarOutlined,
  ThunderboltOutlined,
  WarningFilled,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, InputNumber, Select, Skeleton, Switch } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { AiDestination, AiProfile, AiProfileKind, ProbeResult, ReasoningEffort } from "../ai/types";

const REASONING_EFFORT_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: "", label: "Provider default" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "max", label: "Max" },
];

const DESTINATION_OPTIONS: { value: AiDestination; label: string }[] = [
  { value: "local_ai", label: "Local AI (on-machine)" },
  { value: "hosted_ai", label: "Hosted AI (external — excludes privileged items)" },
];

const KIND_OPTIONS: { value: AiProfileKind; label: string }[] = [
  { value: "local_ollama", label: "Local Ollama (local_ai)" },
  { value: "hermes_local", label: "Nous Hermes local (local_ai)" },
  { value: "openai_compatible", label: "OpenAI-compatible" },
  { value: "openai", label: "OpenAI (hosted_ai)" },
  { value: "anthropic", label: "Anthropic Claude (hosted_ai)" },
];

const KIND_LABELS: Record<AiProfileKind, string> = {
  local_ollama: "Local Ollama",
  hermes_local: "Nous Hermes (local)",
  openai_compatible: "OpenAI-compatible",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
};

interface ProfileDraft {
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

function emptyDraft(): ProfileDraft {
  return {
    id: null,
    name: "",
    kind: "local_ollama",
    destination: "local_ai",
    base_url: "http://localhost:11434",
    model_id: "llama3.1:8b",
    reasoning_effort: "",
    api_key_env: "",
    timeout_s: 60,
    supports_tools: true,
    enabled: true,
    is_default: false,
  };
}

function draftFromProfile(p: AiProfile): ProfileDraft {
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

export function useAiProfiles(enabled: boolean) {
  return useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<AiProfile[]>("ai/profiles"),
    enabled,
  });
}

export function AiProvidersCentre({
  data,
  isPending,
  error,
}: {
  data: AiProfile[] | undefined;
  isPending: boolean;
  error?: Error | null;
}) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();

  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const [probeState, setProbeState] = useState<{ profileName: string; result: ProbeResult } | null>(null);

  const saveMut = useMutation({
    mutationFn: (d: ProfileDraft) => {
      const payload = {
        name: d.name.trim(),
        kind: d.kind,
        destination: d.destination,
        base_url: d.base_url.trim(),
        model_id: d.model_id.trim(),
        reasoning_effort: d.reasoning_effort,
        api_key_env: d.api_key_env.trim(),
        timeout_s: d.timeout_s,
        supports_tools: d.supports_tools,
        enabled: d.enabled,
        is_default: d.is_default,
      };
      if (d.id !== null) {
        return api<AiProfile>(`ai/profiles/${d.id}`, { method: "PATCH", body: JSON.stringify(payload) });
      }
      return api<AiProfile>("ai/profiles", { method: "POST", body: JSON.stringify(payload) });
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ["ai-profiles"] });
      setDraft(null);
      message.success(`Saved AI provider "${saved.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not save AI provider.");
    },
  });

  const setDefaultMut = useMutation({
    mutationFn: (id: number) =>
      api<AiProfile>(`ai/profiles/${id}`, { method: "PATCH", body: JSON.stringify({ is_default: true, enabled: true }) }),
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ["ai-profiles"] });
      message.success(`"${saved.name}" is now the default AI provider.`);
    },
    onError: (err: Error) => message.error(err.message || "Could not update default provider."),
  });

  const probeMut = useMutation({
    mutationFn: async (p: AiProfile) => ({
      profileName: p.name,
      result: await api<ProbeResult>(`ai/profiles/${p.id}/probe`, { method: "POST" }),
    }),
    onSuccess: (res) => setProbeState(res),
    onError: (err: Error) => message.error(err.message || "Probe failed."),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api(`ai/profiles/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ai-profiles"] });
      message.success("AI provider deleted.");
    },
    onError: (err: Error) => message.error(err.message || "Could not delete AI provider."),
  });

  function confirmDelete(p: AiProfile) {
    modal.confirm({
      title: `Delete AI provider "${p.name}"?`,
      icon: <ExclamationCircleOutlined />,
      content: "Past questions keep their answers, but this provider will no longer be available for new questions.",
      okText: "Delete",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => deleteMut.mutateAsync(p.id),
    });
  }

  function applyKindDefaults(kind: AiProfileKind) {
    setDraft((prev) => {
      if (!prev) return prev;
      if (kind === "local_ollama") {
        return {
          ...prev,
          kind,
          destination: "local_ai",
          base_url: "http://localhost:11434",
          model_id: "llama3.1:8b",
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
      return { ...prev, kind };
    });
  }

  const profiles = data ?? [];
  const needsBaseUrl =
    draft !== null &&
    (draft.kind === "local_ollama" || draft.kind === "hermes_local" || draft.kind === "openai_compatible");
  const needsApiKeyEnv =
    draft !== null &&
    (draft.kind === "openai" || draft.kind === "anthropic" || draft.kind === "openai_compatible");

  return (
    <>
      <div className="settings-block">
        <h2>AI providers</h2>
        <p className="settings-lead">
          Configure local models and hosted API providers used for scoped case Q&amp;A. Hosted providers authenticate via
          an API key environment variable and automatically exclude privileged or restricted material.
        </p>

        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 14 }}
          message={
            <span>
              Looking for <strong>Codex CLI</strong> or <strong>Claude Code</strong>? Download, install, and sign in to
              an isolated copy under <Link to="/settings?section=ai-agents">Settings → AI agents</Link>.
            </span>
          }
        />

        <div className="settings-actions" style={{ marginTop: 0, marginBottom: 14 }}>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => setDraft(emptyDraft())}
            disabled={draft !== null}
          >
            Add provider
          </Button>
        </div>

        {error && (
          <Alert
            style={{ marginBottom: 12 }}
            type="warning"
            showIcon
            message="Could not load AI providers"
            description={error.message}
          />
        )}

        {probeState && (
          <Alert
            style={{ marginBottom: 12 }}
            type={probeState.result.ok ? "success" : "warning"}
            showIcon
            closable
            onClose={() => setProbeState(null)}
            message={`${probeState.profileName}: ${probeState.result.ok ? "Reachable" : "Probe failed"}`}
            description={probeState.result.detail}
          />
        )}

        {draft && (
          <div className="settings-backup-controls" style={{ marginBottom: 16, paddingBottom: 14, borderBottom: "1px solid var(--border)" }}>
            <strong style={{ fontSize: 14 }}>{draft.id !== null ? `Edit "${draft.name}"` : "New AI provider"}</strong>
            <div>
              <label className="settings-field-label" htmlFor="ai-prof-name">Name</label>
              <Input
                id="ai-prof-name"
                value={draft.name}
                placeholder="Provider profile name"
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </div>
            <div>
              <label className="settings-field-label" htmlFor="ai-prof-kind">Provider kind</label>
              <Select
                id="ai-prof-kind"
                style={{ width: "100%" }}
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
                  style={{ width: "100%" }}
                  value={draft.destination}
                  options={DESTINATION_OPTIONS}
                  onChange={(destination) => setDraft({ ...draft, destination })}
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
                  onChange={(e) => setDraft({ ...draft, base_url: e.target.value })}
                />
              </div>
            )}
            <div>
              <label className="settings-field-label" htmlFor="ai-prof-model">Model ID</label>
              <Input
                id="ai-prof-model"
                value={draft.model_id}
                placeholder="e.g. llama3.1:8b or gpt-4.1-mini"
                onChange={(e) => setDraft({ ...draft, model_id: e.target.value })}
              />
            </div>
            {draft.kind !== "hermes_local" && (
              <div>
                <label className="settings-field-label" htmlFor="ai-prof-reasoning">Default reasoning effort</label>
                <Select
                  id="ai-prof-reasoning"
                  style={{ width: "100%" }}
                  value={draft.reasoning_effort}
                  options={REASONING_EFFORT_OPTIONS}
                  onChange={(reasoning_effort) => setDraft({ ...draft, reasoning_effort })}
                />
              </div>
            )}
            {needsApiKeyEnv && (
              <div>
                <label className="settings-field-label" htmlFor="ai-prof-env">API key environment variable</label>
                <Input
                  id="ai-prof-env"
                  value={draft.api_key_env}
                  placeholder="OPENAI_API_KEY (variable name only, never the key itself)"
                  onChange={(e) => setDraft({ ...draft, api_key_env: e.target.value })}
                />
              </div>
            )}
            <label className="settings-control-row">
              <span>Timeout (seconds)</span>
              <InputNumber
                min={5}
                max={600}
                value={draft.timeout_s}
                onChange={(v) => setDraft({ ...draft, timeout_s: typeof v === "number" ? v : 60 })}
                style={{ width: 96 }}
              />
            </label>
            <label className="settings-control-row">
              <span>Tool calling</span>
              <Switch
                checked={draft.supports_tools}
                onChange={(checked) => setDraft({ ...draft, supports_tools: checked })}
              />
            </label>
            <label className="settings-control-row">
              <span>Enabled</span>
              <Switch checked={draft.enabled} onChange={(checked) => setDraft({ ...draft, enabled: checked })} />
            </label>
            <label className="settings-control-row">
              <span>Default provider</span>
              <Switch checked={draft.is_default} onChange={(checked) => setDraft({ ...draft, is_default: checked })} />
            </label>
            <div className="settings-actions" style={{ marginTop: 4 }}>
              <Button
                type="primary"
                loading={saveMut.isPending}
                disabled={!draft.name.trim() || !draft.model_id.trim()}
                onClick={() => saveMut.mutate(draft)}
              >
                {draft.id !== null ? "Save changes" : "Create provider"}
              </Button>
              <Button onClick={() => setDraft(null)}>Cancel</Button>
            </div>
          </div>
        )}

        {isPending ? (
          <Skeleton active paragraph={{ rows: 3 }} />
        ) : error ? null : profiles.length === 0 ? (
          <p className="settings-proc-meta">No AI providers configured yet. Add a local or hosted provider above.</p>
        ) : (
          <ul className="settings-proc-list" aria-label="Configured AI providers">
            {profiles.map((p) => (
              <li key={p.id} className="settings-backup-row">
                <div className="settings-backup-main">
                  <div>
                    <strong>{p.name}</strong>{" "}
                    <span className="settings-proc-meta">
                      {KIND_LABELS[p.kind] ?? p.kind} · {p.model_id}
                    </span>
                  </div>
                  <span className="settings-proc-meta">
                    {p.destination === "local_ai" ? "Local AI" : "Hosted AI"}
                    {p.is_default ? " · Default" : ""}
                    {!p.enabled ? " · Disabled" : ""}
                    {p.destination === "hosted_ai" && (
                      <>
                        {" · "}
                        {p.has_api_key ? (
                          <>
                            <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 4 }} />
                            API key set ({p.api_key_env || "default env"})
                          </>
                        ) : (
                          <>
                            <WarningFilled style={{ color: "var(--warn, #9a6700)", marginRight: 4 }} />
                            API key missing ({p.api_key_env || "default env"})
                          </>
                        )}
                      </>
                    )}
                    {p.base_url ? ` · ${p.base_url}` : ""}
                  </span>
                </div>
                <div className="settings-backup-actions">
                  {!p.is_default && (
                    <Button
                      size="small"
                      type="text"
                      icon={<StarOutlined />}
                      loading={setDefaultMut.isPending}
                      onClick={() => setDefaultMut.mutate(p.id)}
                    >
                      Set default
                    </Button>
                  )}
                  <Button
                    size="small"
                    type="text"
                    icon={<ThunderboltOutlined />}
                    loading={probeMut.isPending}
                    onClick={() => probeMut.mutate(p)}
                  >
                    Probe
                  </Button>
                  <Button
                    size="small"
                    type="text"
                    icon={<EditOutlined />}
                    onClick={() => setDraft(draftFromProfile(p))}
                  >
                    Edit
                  </Button>
                  <Button
                    size="small"
                    danger
                    type="text"
                    icon={<DeleteOutlined />}
                    loading={deleteMut.isPending}
                    onClick={() => confirmDelete(p)}
                  >
                    Delete
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

export function AiProvidersRight() {
  return (
    <PanelSection title="AI provider security">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          API keys are the default way to send case content to hosted providers. Store only the environment variable
          name here (such as <code>OPENAI_API_KEY</code> or <code>ANTHROPIC_API_KEY</code>) — raw keys are never saved
          in the database.
        </p>
        <p style={{ margin: "0 0 10px" }}>
          Hosted providers (<code>hosted_ai</code>) never receive items with active privilege assessments or
          non-shareable restrictions. Local providers (<code>local_ai</code>) keep all prompts on this machine.
        </p>
        <PropertyList labelWidth={96}>
          <Prop label="Local AI">Ollama, Hermes</Prop>
          <Prop label="Hosted AI">OpenAI, Anthropic</Prop>
        </PropertyList>
      </div>
    </PanelSection>
  );
}
