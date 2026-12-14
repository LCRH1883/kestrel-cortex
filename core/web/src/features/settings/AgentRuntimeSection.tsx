import {
  CheckCircleFilled,
  ClearOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  SaveOutlined,
  WarningFilled,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, InputNumber, Skeleton, Switch } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { type AgentEnforcementDto, EnforcementLines } from "./AgentEnforcement";
import { ManagedAgentsInstallBlock } from "./ManagedAgentsInstallBlock";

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

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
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
      title: "Purge CLI transcripts and debug logs?",
      icon: <ExclamationCircleOutlined />,
      content:
        "This deletes Claude Code, Codex CLI, and Gemini CLI session transcripts and debug logs from the isolated agent folder. Your sign-ins, API configs, and saved Cortex Case records are kept.",
      okText: "Purge transcripts",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => cleanupMutation.mutateAsync("transcripts"),
    });
  }

  if (isPending) {
    return (
      <div className="settings-block">
        <Skeleton active paragraph={{ rows: 6 }} />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="settings-block">
        <div className="warn-line">Could not load AI agent runtime settings.</div>
      </div>
    );
  }

  const { config, storage } = data;
  const { categories } = storage;

  return (
    <>
      <ManagedAgentsInstallBlock />

      <div className="settings-block">
        <h2>Tool permissions</h2>
        <p className="settings-lead">
          Managed AI CLIs default to MCP-only access with shell execution disabled. Enable optional built-in tools only
          when a workflow requires them.
        </p>

        <div className="settings-backup-controls">
          <label className="settings-control-row">
            <span>
              <strong>Allow scratch file &amp; edit tools</strong> (<code>Read</code>, <code>Edit</code>,{" "}
              <code>Write</code>)
            </span>
            <Switch
              checked={allowFileTools}
              onChange={setAllowFileTools}
              aria-label="Allow scratch file and edit tools"
            />
          </label>
          <p className="settings-note" style={{ marginTop: -4 }}>
            Confined strictly to each run&apos;s isolated scratch directory (<code>scratch/&lt;run_id&gt;/</code>).
            Shell execution stays disabled and original vault files are never mounted.
          </p>

          <label className="settings-control-row">
            <span>
              <strong>Allow built-in web search</strong> (<code>WebSearch</code>)
            </span>
            <Switch checked={allowWebSearch} onChange={setAllowWebSearch} aria-label="Allow built-in web search" />
          </label>
          <p className="settings-note" style={{ marginTop: -4 }}>
            Off by default. Combining web search with untrusted third-party documents increases prompt-injection
            exfiltration risk. Automated scraping of restricted external sites remains prohibited.
          </p>

          <label className="settings-control-row">
            <span>Keep CLI session files on disk for resume</span>
            <Switch
              checked={persistSessions}
              onChange={setPersistSessions}
              aria-label="Keep CLI session files on disk"
            />
          </label>
          <p className="settings-note" style={{ marginTop: -4 }}>
            Off by default: one-shot runs pass <code>--no-session-persistence</code> / <code>--ephemeral</code> so CLI
            transcripts are not duplicated on disk.
          </p>
        </div>
      </div>

      <div className="settings-block">
        <h2>Scratch, caches &amp; storage</h2>
        <p className="settings-lead">
          All managed CLI homes, package caches, and per-run scratch directories are isolated under{" "}
          <code>{storage.root_dir}</code>. Auth credentials and config files are protected and never auto-deleted.
        </p>

        {storage.data_dir_problem && (
          <div className="settings-status-line settings-status-warn" role="alert">
            <WarningFilled />
            <span>{storage.data_dir_problem}</span>
          </div>
        )}

        <div
          className={`settings-status-line ${
            storage.over_cap ? "settings-status-warn" : "settings-status-ok"
          }`}
        >
          {storage.over_cap ? (
            <>
              <WarningFilled />
              <span>
                Prunable storage ({formatBytes(storage.prunable_bytes)}) exceeds cap ({config.max_storage_mb} MB). Run
                cleanup below.
              </span>
            </>
          ) : (
            <>
              <CheckCircleFilled />
              <span>
                Prunable storage: {formatBytes(storage.prunable_bytes)} of {config.max_storage_mb} MB cap
                {storage.free_gb !== null ? ` · ${storage.free_gb} GB free on disk` : ""}.
              </span>
            </>
          )}
        </div>

        <PropertyList labelWidth={190}>
          <Prop label="Scratch & temp">
            {formatBytes(categories.scratch.bytes)} ({categories.scratch.files} files
            {storage.active_runs > 0 ? `, ${storage.active_runs} active run(s) protected` : ""})
          </Prop>
          <Prop label="CLI transcripts & logs">
            {formatBytes(categories.transcripts.bytes)} ({categories.transcripts.files} files)
          </Prop>
          <Prop label="Package & npm caches">
            {formatBytes(categories.caches.bytes)} ({categories.caches.files} files)
          </Prop>
          <Prop label="Installed CLI binaries">
            {formatBytes(categories.binaries.bytes)} ({categories.binaries.old_versions_count ?? 0} old version(s)
            removable, {formatBytes(categories.binaries.old_versions_bytes ?? 0)})
          </Prop>
          <Prop label="Protected auth & config">
            {formatBytes(categories.protected.bytes)} ({categories.protected.files} files — never auto-deleted)
          </Prop>
          <Prop label="Last cleanup">
            {config.last_cleanup_at
              ? `${formatDateTime(config.last_cleanup_at)} · freed ${formatBytes(config.last_cleanup_freed_bytes)} (${config.last_cleanup_summary})`
              : "Never run"}
          </Prop>
        </PropertyList>

        <div className="settings-actions">
          <Button
            icon={<ClearOutlined />}
            loading={cleanupMutation.isPending}
            onClick={() => cleanupMutation.mutate("scratch_and_caches")}
          >
            Clean scratch &amp; caches
          </Button>
          <Button
            danger
            icon={<DeleteOutlined />}
            loading={cleanupMutation.isPending}
            onClick={confirmPurgeTranscripts}
          >
            Purge transcripts &amp; logs
          </Button>
          <Button
            icon={<DeleteOutlined />}
            disabled={(categories.binaries.old_versions_count ?? 0) === 0}
            loading={cleanupMutation.isPending}
            onClick={() => cleanupMutation.mutate("old_versions")}
          >
            Remove old versions
          </Button>
          <Button
            loading={cleanupMutation.isPending}
            onClick={() => cleanupMutation.mutate("auto_policy")}
          >
            Run retention cap now
          </Button>
        </div>
      </div>

      <div className="settings-block">
        <h2>Automatic cleanup policy</h2>
        <p className="settings-lead">
          Nightly pruning enforces both maximum age and maximum prunable size, deleting the oldest scratch folders,
          caches, and CLI logs first while preserving logins and active runs.
        </p>

        <div className="settings-backup-controls">
          <label className="settings-control-row">
            <span>Enable nightly automatic cleanup</span>
            <Switch
              checked={autoCleanup}
              onChange={setAutoCleanup}
              aria-label="Enable nightly automatic cleanup"
            />
          </label>
          <label className="settings-control-row">
            <span>Max age for scratch &amp; logs (days)</span>
            <InputNumber
              min={1}
              max={365}
              value={retentionDays}
              onChange={(v) => setRetentionDays(typeof v === "number" ? v : 7)}
              style={{ width: 96 }}
            />
          </label>
          <label className="settings-control-row">
            <span>Max prunable storage cap (MB)</span>
            <InputNumber
              min={50}
              max={50000}
              step={50}
              value={maxStorageMb}
              onChange={(v) => setMaxStorageMb(typeof v === "number" ? v : 500)}
              style={{ width: 112 }}
            />
          </label>
          <label className="settings-control-row">
            <span>Previous CLI versions to keep (rollback)</span>
            <InputNumber
              min={0}
              max={5}
              value={keepVersions}
              onChange={(v) => setKeepVersions(typeof v === "number" ? v : 1)}
              style={{ width: 96 }}
            />
          </label>
        </div>

        <div className="settings-actions">
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={saveMutation.isPending}
            onClick={() => saveMutation.mutate()}
          >
            Save policy
          </Button>
          {config.next_run && (
            <span className="settings-proc-meta">
              Next automatic cleanup: {formatDateTime(config.next_run)}
            </span>
          )}
        </div>
      </div>
    </>
  );
}

export function AgentRuntimeRight({
  specs,
  enforcement,
}: {
  specs: CliSpecDto[];
  enforcement?: Record<string, AgentEnforcementDto>;
}) {
  return (
    <>
      <PanelSection title="Protected vs. safe to clean">
        <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: 1.5, color: "var(--ink-2)" }}>
          <p style={{ margin: "0 0 8px" }}>
            Each CLI runs with an isolated config folder inside Cortex Case&apos;s data directory so your personal
            machine folders are never touched.
          </p>
          {specs.map((s) => (
            <div key={s.agent_id} style={{ marginBottom: 12 }}>
              <div style={{ fontWeight: 600, color: "var(--ink)" }}>{s.display_name}</div>
              <div>
                <strong>Kept:</strong> <code>{s.protected_paths.join(", ")}</code>
              </div>
              <div>
                <strong>Cleaned:</strong> <code>{s.prunable_paths.join(", ")}</code>
              </div>
              <div style={{ fontSize: 12, color: "var(--ink-3)" }}>{s.ephemeral_note}</div>
              {enforcement?.[s.agent_id] && <EnforcementLines e={enforcement[s.agent_id]} />}
            </div>
          ))}
        </div>
      </PanelSection>
      <PanelSection title="Confinement rules">
        <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: 1.5, color: "var(--ink-2)" }}>
          <p style={{ margin: "0 0 8px" }}>
            <strong>MCP-only default:</strong> built-in shell, file, edit, and web tools stay disabled unless opted in.
          </p>
          <p style={{ margin: 0 }}>
            <strong>Active runs:</strong> scratch directories marked active are skipped by manual and scheduled cleanup.
          </p>
        </div>
      </PanelSection>
    </>
  );
}
