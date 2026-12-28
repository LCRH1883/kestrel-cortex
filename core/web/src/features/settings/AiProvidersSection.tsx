import {
  CloudUploadOutlined,
  DeleteOutlined,
  DesktopOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  KeyOutlined,
  PlusOutlined,
  StarOutlined,
  ThunderboltOutlined,
} from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton, Switch } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { AiProfile, AiProfileKind, ProbeResult } from "../ai/types";
import { AiKeyField } from "./AiKeyField";
import { AiModelForm, draftFromProfile, emptyDraft, type ProfileDraft } from "./AiModelForm";
import { EmbeddedModels } from "./EmbeddedModels";
import { keyLabel } from "./keyWords";
import { Block, SectionHead, SettingRow } from "./SettingsParts";

const KIND_LABELS: Record<AiProfileKind, string> = {
  local_ollama: "Local Ollama",
  hermes_local: "Nous Hermes (local)",
  openai_compatible: "OpenAI-compatible",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
  gemini: "Google Gemini",
};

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
  const rowMenu = useContextMenuAt();

  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const [keyOpen, setKeyOpen] = useState<number | null>(null);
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
    onSuccess: (saved, d) => {
      queryClient.invalidateQueries({ queryKey: ["ai-profiles"] });
      setDraft(null);
      // A new online provider needs a key next.
      if (d.id === null && saved.destination === "hosted_ai" && !saved.has_api_key) setKeyOpen(saved.id);
      message.success(`Saved AI model "${saved.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not save AI model.");
    },
  });

  const setDefaultMut = useMutation({
    mutationFn: (id: number) =>
      api<AiProfile>(`ai/profiles/${id}`, { method: "PATCH", body: JSON.stringify({ is_default: true, enabled: true }) }),
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ["ai-profiles"] });
      message.success(`"${saved.name}" is now the default AI model.`);
    },
    onError: (err: Error) => message.error(err.message || "Could not update default model."),
  });

  const enableMut = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) =>
      api<AiProfile>(`ai/profiles/${id}`, { method: "PATCH", body: JSON.stringify({ enabled }) }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ai-profiles"] }),
    onError: (err: Error) => message.error(err.message || "Could not change the model."),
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
      message.success("AI model deleted.");
    },
    onError: (err: Error) => message.error(err.message || "Could not delete AI model."),
  });

  function confirmDelete(p: AiProfile) {
    modal.confirm({
      title: `Delete AI model "${p.name}"?`,
      icon: <ExclamationCircleOutlined />,
      content: "Past questions keep their answers, but this model will no longer be available for new questions.",
      okText: "Delete",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => deleteMut.mutateAsync(p.id),
    });
  }

  const profiles = data ?? [];
  const items = (p: AiProfile): ContextMenuItem[] => [
    { key: "test", label: "Test", icon: <ThunderboltOutlined />, disabled: probeMut.isPending, reason: "Busy", onSelect: () => probeMut.mutate(p) },
    { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: () => setDraft(draftFromProfile(p)) },
    ...(p.destination === "hosted_ai" || p.key.env_name
      ? [{ key: "key", label: "API key…", icon: <KeyOutlined />, onSelect: () => setKeyOpen(p.id) }]
      : []),
    ...(p.is_default
      ? []
      : [{ key: "default", label: "Use as the default model", icon: <StarOutlined />, disabled: setDefaultMut.isPending, reason: "Busy", onSelect: () => setDefaultMut.mutate(p.id) }]),
    { type: "divider" as const },
    { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, disabled: deleteMut.isPending, reason: "Busy", onSelect: () => confirmDelete(p) },
  ];

  return (
    <>
      <SectionHead
        title="AI models"
        lead="Choose which AI may help you. It only suggests; you accept or dismiss."
        how={<AiProvidersHow />}
        action={
          <Button type="primary" icon={<PlusOutlined />} disabled={draft !== null} onClick={() => setDraft(emptyDraft())}>
            Add a model
          </Button>
        }
      />
      {error && <Alert type="warning" showIcon title="Could not load AI models" description={error.message} />}
      {probeState && (
        <Alert
          type={probeState.result.ok ? "success" : "warning"}
          showIcon
          closable
          onClose={() => setProbeState(null)}
          title={`${probeState.profileName}: ${probeState.result.ok ? "it answers" : "the test failed"}`}
          description={probeState.result.detail}
        />
      )}
      {draft && (
        <AiModelForm
          draft={draft}
          onChange={(next) => setDraft((prev) => (prev ? next(prev) : prev))}
          onSave={() => saveMut.mutate(draft)}
          onCancel={() => setDraft(null)}
          saving={saveMut.isPending}
        />
      )}
      {isPending ? (
        <Skeleton active paragraph={{ rows: 3 }} />
      ) : error ? null : profiles.length === 0 ? (
        <p className="settings-proc-meta set-gap">No AI models set up yet. Add one on this computer or an online one.</p>
      ) : (
        <ul className="settings-proc-list set-models" aria-label="AI models">
          {profiles.map((p) => {
            const online = p.destination === "hosted_ai";
            const needsKey = online && !p.has_api_key;
            return (
              <li key={p.id} className="settings-backup-row" {...rowMenu.bind(() => items(p))}>
                <span className="set-model-icon">{online ? <CloudUploadOutlined aria-hidden /> : <DesktopOutlined aria-hidden />}</span>
                <div className="settings-backup-main">
                  <span className="set-name">
                    <strong>{p.name}</strong>
                    <span className="chip--tag">{online ? "Online" : "On this computer"}</span>
                    {p.is_default && <span className="chip--tag">Default</span>}
                    {online && <StatusChip tone={needsKey ? "warn" : "ok"}>{keyLabel(p.key)}</StatusChip>}
                  </span>
                  <span>
                    {online
                      ? "May read: items in the case you ask about. Never privileged or restricted items."
                      : "May read: items in the case you ask about. Nothing leaves this computer."}
                  </span>
                  <span className="settings-proc-meta">
                    {KIND_LABELS[p.kind] ?? p.kind} · {p.model_id}{p.base_url ? ` · ${p.base_url}` : ""}
                  </span>
                </div>
                <div className="settings-backup-actions">
                  {needsKey && <Button size="small" onClick={() => setKeyOpen(p.id)}>Add key</Button>}
                  <span className="set-switch-word">{p.enabled ? "Enabled" : "Off"}</span>
                  <Switch
                    aria-label={`${p.name} enabled`}
                    checked={p.enabled}
                    loading={enableMut.isPending && enableMut.variables?.id === p.id}
                    onChange={(enabled) => enableMut.mutate({ id: p.id, enabled })}
                  />
                  <MoreMenu label={`More actions for ${p.name}`} items={items(p)} />
                </div>
                {keyOpen === p.id && (
                  <div className="settings-row-below">
                    <AiKeyField
                      name={p.name}
                      path={`ai/profiles/${p.id}/key`}
                      state={p.key}
                      onChanged={() => queryClient.invalidateQueries({ queryKey: ["ai-profiles"] })}
                      onClose={() => setKeyOpen(null)}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {rowMenu.menu}
      <EmbeddedModels />
      <Block title="Other AI on this computer">
        <SettingRow label="Speech to text" hint="Turns voice notes into transcripts.">
          <Link to="/settings?section=speech">Open</Link>
        </SettingRow>
        <SettingRow label="Meaning search" hint="Finds passages that say the same thing in other words.">
          <Link to="/settings?section=meaning-search">Open</Link>
        </SettingRow>
        <SettingRow label="Command-line agents" hint="Claude Code, Codex CLI and Gemini CLI: install and connect a separate copy.">
          <Link to="/settings?section=ai-agents">Open</Link>
        </SettingRow>
      </Block>
    </>
  );
}

function AiProvidersHow() {
  return (
    <>
        <p>
          API keys are the default way to send case content to hosted providers. An environment variable such as{" "}
          <code>OPENAI_API_KEY</code> is used first, if it is set. In the desktop app you can also save a key here: it
          goes into this computer&apos;s own password store, never into the database or a backup, and is not shown again.
        </p>
        <p>
          Hosted providers (<code>hosted_ai</code>) never receive items with active privilege assessments or
          non-shareable restrictions. Local providers (<code>local_ai</code>) keep all prompts on this machine.
        </p>
        <PropertyList labelWidth={96}>
          <Prop label="Local AI">Ollama, Hermes</Prop>
          <Prop label="Hosted AI">OpenAI, Anthropic, Google Gemini</Prop>
        </PropertyList>
      </>
  );
}
