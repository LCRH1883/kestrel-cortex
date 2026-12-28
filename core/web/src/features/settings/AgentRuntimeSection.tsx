import { ExclamationCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, InputNumber, Skeleton, Switch } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { type AgentEnforcementDto, EnforcementLines } from "./AgentEnforcement";
import { formatBytes } from "./storage";
import { ManagedAgentsInstallBlock } from "./ManagedAgentsInstallBlock";
import { Block, Field, SectionHead, SettingRow, StatusBand } from "./SettingsParts";

export interface AgentRuntimeConfigDto {
  allow_scratch_file_tools: boolean;
  allow_web_search: boolean;
  persist_cli_sessions: boolean;
  auto_cleanup_enabled: boolean;
  retention_days: number;
  max_storage_mb: number;
  keep_previous_versions: number;
  last_cleanup_at: string | null;
  last_cleanup_freed_bytes: number;
  last_cleanup_summary: string;
  next_run: string | null;
  updated_at: string | null;
}

export interface AgentStorageCategory {
  bytes: number;
  files: number;
  old_versions_count?: number;
  old_versions_bytes?: number;
}

export interface AgentStorageDto {
  root_dir: string;
  data_dir_problem?: string | null;
  free_gb: number | null;
  total_bytes: number;
  prunable_bytes: number;
  cap_bytes: number;
  over_cap: boolean;
  active_runs: number;
  categories: {
    scratch: AgentStorageCategory;
    transcripts: AgentStorageCategory;
    caches: AgentStorageCategory;
    binaries: AgentStorageCategory;
    protected: AgentStorageCategory;
  };
  agents: Array<{
    agent_id: string;
    display_name: string;
    transcripts_bytes: number;
    protected_bytes: number;
    binaries_bytes: number;
    old_versions_count: number;
    old_versions_bytes: number;
  }>;
}

export interface CliSpecDto {
  agent_id: string;
  display_name: string;
  home_env_var: string;
  protected_paths: string[];
  prunable_paths: string[];
  ephemeral_note: string;
}

export interface AgentRuntimeOverview {
  config: AgentRuntimeConfigDto;
  storage: AgentStorageDto;
  cli_specs: CliSpecDto[];
  enforcement?: Record<string, AgentEnforcementDto>;
}

interface CleanupResponse {
  scope: string;
  freed_bytes: number;
  removed_count: number;
  summary: string;
  config: AgentRuntimeConfigDto;
  storage: AgentStorageDto;
}

export function useAgentRuntimeOverview(enabled: boolean) {
  return useQuery({
    queryKey: ["settings-ai-agents"],
    queryFn: () => api<AgentRuntimeOverview>("settings/ai-agents"),
    enabled,
  });
}

export function AgentRuntimeCentre({
  data,
  isPending,
}: {
  data: AgentRuntimeOverview | undefined;
  isPending: boolean;
}) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();

  const [allowFileTools, setAllowFileTools] = useState(false);
  const [allowWebSearch, setAllowWebSearch] = useState(false);
  const [persistSessions, setPersistSessions] = useState(false);
  const [autoCleanup, setAutoCleanup] = useState(true);
  const [retentionDays, setRetentionDays] = useState(7);
  const [maxStorageMb, setMaxStorageMb] = useState(500);
  const [keepVersions, setKeepVersions] = useState(1);

  useEffect(() => {
    const c = data?.config;
    if (!c) return;
    setAllowFileTools(c.allow_scratch_file_tools);
    setAllowWebSearch(c.allow_web_search);
    setPersistSessions(c.persist_cli_sessions);
    setAutoCleanup(c.auto_cleanup_enabled);
    setRetentionDays(c.retention_days);
    setMaxStorageMb(c.max_storage_mb);
    setKeepVersions(c.keep_previous_versions);
  }, [data?.config]);

  const saveMutation = useMutation({
    mutationFn: () =>
      api<AgentRuntimeOverview>("settings/ai-agents", {
        method: "PATCH",
        body: JSON.stringify({
          allow_scratch_file_tools: allowFileTools,
          allow_web_search: allowWebSearch,
          persist_cli_sessions: persistSessions,
          auto_cleanup_enabled: autoCleanup,
          retention_days: retentionDays,
          max_storage_mb: maxStorageMb,
          keep_previous_versions: keepVersions,
        }),
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(["settings-ai-agents"], res);
      message.success("AI agent runtime and cleanup policy saved.");
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not save AI agent settings.");
    },
  });

  const cleanupMutation = useMutation({
    mutationFn: (scope: "scratch_and_caches" | "transcripts" | "old_versions" | "auto_policy") =>
      api<CleanupResponse>("settings/ai-agents/cleanup", {
        method: "POST",
        body: JSON.stringify({ scope }),
      }),
    onSuccess: (res) => {
      queryClient.setQueryData<AgentRuntimeOverview | undefined>(["settings-ai-agents"], (prev) =>
        prev ? { ...prev, config: res.config, storage: res.storage } : prev,
      );
      message.success(`${res.summary} Freed ${formatBytes(res.freed_bytes)}.`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Cleanup failed.");
    },
  });

  function confirmPurgeTranscripts() {
    modal.confirm({
      title: "Delete transcripts and logs?",
      icon: <ExclamationCircleOutlined />,
      content:
        "This deletes Claude Code, Codex CLI, and Gemini CLI session transcripts and debug logs from the isolated agent folder. Your sign-ins, API configs, and saved Cortex Case records are kept.",
      okText: "Delete them",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => cleanupMutation.mutateAsync("transcripts"),
    });
  }

  const head = (
    <SectionHead
      title="Command-line agents"
      lead="Helper programs that read a case and suggest work. They cannot change your originals."
      how={<AgentRuntimeHow specs={data?.cli_specs ?? []} enforcement={data?.enforcement} />}
    />
  );
  if (isPending) return <>{head}<Skeleton active paragraph={{ rows: 6 }} /></>;
  if (!data) return <>{head}<div className="warn-line set-gap">Could not load AI agent runtime settings.</div></>;

  const { config, storage } = data;
  const { categories } = storage;
  const c = config;
  const changed =
    allowFileTools !== c.allow_scratch_file_tools || allowWebSearch !== c.allow_web_search ||
    persistSessions !== c.persist_cli_sessions || autoCleanup !== c.auto_cleanup_enabled ||
    retentionDays !== c.retention_days || maxStorageMb !== c.max_storage_mb || keepVersions !== c.keep_previous_versions;
  const oldVersions = categories.binaries.old_versions_count ?? 0;
  const busy = cleanupMutation.isPending;
  const toggle = (checked: boolean, onChange: (v: boolean) => void, name: string) => (
    <>
      <span className="set-switch-word">{checked ? "On" : "Off"}</span>
      <Switch checked={checked} onChange={onChange} aria-label={name} />
    </>
  );

  return (
    <>
      {head}
      <ManagedAgentsInstallBlock />

      <Block title="What agents may do" hint="All three are off unless you turn them on. Save to apply.">
        <SettingRow
          label="Work with files in a scratch folder"
          hint="Read, edit and write in each run’s own folder only. Your evidence files are never in it, and agents cannot run commands."
        >
          {toggle(allowFileTools, setAllowFileTools, "Allow scratch file and edit tools")}
        </SettingRow>
        <SettingRow label="Search the web" hint="A web page or a document could try to mislead the agent into sending text out.">
          {toggle(allowWebSearch, setAllowWebSearch, "Allow built-in web search")}
        </SettingRow>
        <SettingRow
          label="Keep session files"
          hint={`Lets you continue a run later. Session files use ${formatBytes(categories.transcripts.bytes)} now.`}
        >
          {toggle(persistSessions, setPersistSessions, "Keep CLI session files on disk")}
        </SettingRow>
      </Block>

      <Block title="Automatic cleanup" hint="Each night the oldest scratch folders, caches and logs go first. Sign-ins and running work stay.">
        <SettingRow
          label="Clean up every night"
          hint={config.next_run ? `Next: ${formatDateTime(config.next_run)}` : undefined}
        >
          {toggle(autoCleanup, setAutoCleanup, "Enable nightly automatic cleanup")}
        </SettingRow>
        <div className="set-fields set-gap">
          <Field label="Keep for (days)" htmlFor="agent-days">
            <InputNumber id="agent-days" min={1} max={365} value={retentionDays}
              onChange={(v) => setRetentionDays(typeof v === "number" ? v : 7)} />
          </Field>
          <Field label="Most space to use (MB)" htmlFor="agent-mb">
            <InputNumber id="agent-mb" min={50} max={50000} step={50} value={maxStorageMb}
              onChange={(v) => setMaxStorageMb(typeof v === "number" ? v : 500)} />
          </Field>
          <Field label="Old versions to keep" htmlFor="agent-versions">
            <InputNumber id="agent-versions" min={0} max={5} value={keepVersions}
              onChange={(v) => setKeepVersions(typeof v === "number" ? v : 1)} />
          </Field>
        </div>
        <div className="settings-actions">
          <Button type={changed ? "primary" : "default"} loading={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
            Save policy
          </Button>
          {changed && <span className="settings-proc-meta">Not saved yet.</span>}
        </div>
      </Block>

      <Block
        title="Space used"
        action={
          <>
            <Button loading={busy} onClick={() => cleanupMutation.mutate("scratch_and_caches")}>Clean up now</Button>
            <MoreMenu
              label="More cleanup"
              items={[
                { key: "policy", label: "Run the nightly cleanup now", disabled: busy, reason: "Busy", onSelect: () => cleanupMutation.mutate("auto_policy") },
                {
                  key: "versions",
                  label: "Remove old versions",
                  disabled: busy || oldVersions === 0,
                  reason: busy ? "Busy" : "There are no old versions",
                  onSelect: () => cleanupMutation.mutate("old_versions"),
                },
                { key: "transcripts", label: "Delete transcripts and logs…", danger: true, disabled: busy, reason: "Busy", onSelect: confirmPurgeTranscripts },
              ]}
            />
          </>
        }
      >
        {storage.data_dir_problem && <StatusBand tone="warn" role="alert" title={storage.data_dir_problem} />}
        {storage.over_cap && (
          <StatusBand tone="warn" title={`Files that can be cleaned up take ${formatBytes(storage.prunable_bytes)}, more than the ${config.max_storage_mb} MB allowed.`}>
            Choose Clean up now.
          </StatusBand>
        )}
        <PropertyList labelWidth={190}>
          <Prop label="Can be cleaned up">
            {formatBytes(storage.prunable_bytes)} of {config.max_storage_mb} MB allowed
            {storage.free_gb !== null ? ` · ${storage.free_gb} GB free on disk` : ""}
          </Prop>
          <Prop label="Scratch folders">
            {formatBytes(categories.scratch.bytes)} ({categories.scratch.files} files
            {storage.active_runs > 0 ? `, ${storage.active_runs} running and kept` : ""})
          </Prop>
          <Prop label="Transcripts and logs">
            {formatBytes(categories.transcripts.bytes)} ({categories.transcripts.files} files)
          </Prop>
          <Prop label="Package caches">
            {formatBytes(categories.caches.bytes)} ({categories.caches.files} files)
          </Prop>
          <Prop label="Installed programs">
            {formatBytes(categories.binaries.bytes)} ({oldVersions} old {oldVersions === 1 ? "version" : "versions"},{" "}
            {formatBytes(categories.binaries.old_versions_bytes ?? 0)})
          </Prop>
          <Prop label="Sign-ins and settings">
            {formatBytes(categories.protected.bytes)} ({categories.protected.files} files, never deleted by itself)
          </Prop>
          <Prop label="Last cleanup">
            {config.last_cleanup_at
              ? `${formatDateTime(config.last_cleanup_at)} · freed ${formatBytes(config.last_cleanup_freed_bytes)} (${config.last_cleanup_summary})`
              : "Never run"}
          </Prop>
          <Prop label="Folder"><code>{storage.root_dir}</code></Prop>
        </PropertyList>
      </Block>
    </>
  );
}

function AgentRuntimeHow({ specs, enforcement }: { specs: CliSpecDto[]; enforcement?: Record<string, AgentEnforcementDto> }) {
  return (
    <>
      <p>
        You can download Claude Code, Codex CLI and Gemini CLI inside the app. Sign in to the first two, or add an API key;
        Gemini CLI works with an API key only. They are kept in the app&apos;s own agent folder, separate from any copies
        already on your computer, so your personal folders are never touched.
      </p>
      <p>
        Agents use the app&apos;s own case tools. Built-in shell, file, edit and web tools stay off unless you turn them on
        here, and scraping restricted sites stays forbidden. With session files off, runs pass{" "}
        <code>--no-session-persistence</code> or <code>--ephemeral</code>, so nothing is kept twice on disk.
      </p>
      <p>Folders of runs still under way are skipped by every cleanup.</p>
      {specs.map((s) => (
        <section key={s.agent_id}>
          <h3>{s.display_name}</h3>
          <div><strong>Kept:</strong> <code>{s.protected_paths.join(", ")}</code></div>
          <div><strong>Cleaned:</strong> <code>{s.prunable_paths.join(", ")}</code></div>
          <div className="settings-note">{s.ephemeral_note}</div>
          {enforcement?.[s.agent_id] && <EnforcementLines e={enforcement[s.agent_id]} />}
        </section>
      ))}
    </>
  );
}
