import {
  CheckCircleFilled,
  CloudDownloadOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  DownloadOutlined,
  ExclamationCircleOutlined,
  HeartOutlined,
  InfoCircleOutlined,
  KeyOutlined,
  RobotOutlined,
  SaveOutlined,
  UserOutlined,
  WarningFilled,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Form, Input, InputNumber, Select, Skeleton, Switch } from "antd";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { AgentRuntimeCentre, AgentRuntimeRight, useAgentRuntimeOverview } from "./AgentRuntimeSection";
import "./settings.css";
import { backupMenuItems, demoProceedingMenuItems } from "./settingsMenus";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

interface AppMeta {
  version: string;
  edition: string;
  api_version: number;
  sync_protocol: number;
  commit: string;
  schema: { fingerprint: string | null; status: string };
}

interface AccountInfo {
  username: string;
  first_name: string;
  last_name: string;
  email: string;
}

interface SyntheticProceedingSummary {
  code: string;
  title: string;
  court_file_number: string;
}

interface DemoDataStatus {
  has_demo_data: boolean;
  synthetic_proceedings: SyntheticProceedingSummary[];
  synthetic_evidence_count: number;
  real_proceedings_count: number;
  real_evidence_count: number;
}

interface DemoDataRemoveResponse {
  removed_proceedings: number;
  removed_evidence: number;
  summary: string[];
  status: DemoDataStatus;
}

interface BackupScheduleConfig {
  enabled: boolean;
  frequency: "6h" | "daily" | "weekly";
  retention_count: number;
  include_vault: boolean;
  backup_dir: string;
  next_run: string | null;
  updated_at: string | null;
}

interface BackupRecordItem {
  id: number;
  stamp: string;
  trigger: "manual" | "scheduled";
  status: "ok" | "failed";
  include_vault: boolean;
  size_bytes: number;
  sha256: string;
  filename: string;
  detail: string;
  available: boolean;
  created_at: string;
  created_by: string | null;
}

interface BackupsOverview {
  schedule: BackupScheduleConfig;
  backups: BackupRecordItem[];
  storage_dir: string;
  default_storage_dir: string;
  free_gb: number | null;
}

interface AppUpgradeItem {
  id: number;
  from_version: string;
  to_version: string;
  from_schema: string;
  to_schema: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  detail: string;
}

interface UpdatesStatus {
  version: string;
  edition: string;
  commit: string;
  schema: {
    fingerprint: string | null;
    status: string;
    pending_count: number;
    unknown_count: number;
  };
  history: AppUpgradeItem[];
}

type SectionKey = "account" | "backups" | "ai-agents" | "demo-data" | "general";

const LAST_PROCEEDING = "caseorg:lastProceeding";

function parseSection(raw: string | null): SectionKey {
  if (raw === "account" || raw === "backups" || raw === "ai-agents" || raw === "general" || raw === "demo-data") {
    return raw;
  }
  return "demo-data";
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

/*
 * Application settings: /settings. Not tied to one proceeding.
 * Left: settings sections + related admin screens.
 * Centre: selected section (Account, Demo data management, General application info).
 * Right: context notes and safety guarantees.
 */
export function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const section: SectionKey = parseSection(params.get("section"));
  const queryClient = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const copy = (text: string, what: string) => sharedCopy(message, text, what);
  const [lastResult, setLastResult] = useState<DemoDataRemoveResponse | null>(null);
  const [usernameSuccess, setUsernameSuccess] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<boolean>(false);
  const [usernameForm] = Form.useForm<{ username: string; current_password: string }>();
  const [passwordForm] = Form.useForm<{
    current_password: string;
    new_password: string;
    confirm_password: string;
  }>();

  const meta = useQuery({
    queryKey: ["app-meta"],
    queryFn: () => api<AppMeta>("meta"),
  });

  const account = useQuery({
    queryKey: ["settings-account"],
    queryFn: () => api<AccountInfo>("settings/account"),
  });

  const demoStatus = useQuery({
    queryKey: ["demo-data-status"],
    queryFn: () => api<DemoDataStatus>("settings/demo-data"),
  });

  const backups = useQuery({
    queryKey: ["settings-backups"],
    queryFn: () => api<BackupsOverview>("settings/backups"),
  });

  const updates = useQuery({
    queryKey: ["settings-updates"],
    queryFn: () => api<UpdatesStatus>("settings/updates"),
  });

  const agentRuntime = useAgentRuntimeOverview(true);

  const [schedEnabled, setSchedEnabled] = useState(false);
  const [schedFreq, setSchedFreq] = useState<"6h" | "daily" | "weekly">("daily");
  const [schedKeep, setSchedKeep] = useState(7);
  const [schedVault, setSchedVault] = useState(true);
  const [schedDir, setSchedDir] = useState("");

  useEffect(() => {
    const sc = backups.data?.schedule;
    if (!sc) return;
    setSchedEnabled(sc.enabled);
    setSchedFreq(sc.frequency);
    setSchedKeep(sc.retention_count);
    setSchedVault(sc.include_vault);
    setSchedDir(sc.backup_dir || "");
  }, [backups.data?.schedule]);

  const saveScheduleMutation = useMutation({
    mutationFn: () =>
      api<BackupsOverview>("settings/backups/schedule", {
        method: "PATCH",
        body: JSON.stringify({
          enabled: schedEnabled,
          frequency: schedFreq,
          retention_count: schedKeep,
          include_vault: schedVault,
          backup_dir: schedDir.trim(),
        }),
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(["settings-backups"], res);
      message.success(
        res.schedule.enabled ? "Automatic backup schedule saved." : "Automatic backups turned off.",
      );
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not save backup schedule.");
    },
  });

  const runBackupMutation = useMutation({
    mutationFn: () =>
      api<{ backup: BackupRecordItem; overview: BackupsOverview }>("settings/backups/run", {
        method: "POST",
        body: JSON.stringify({ include_vault: schedVault }),
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(["settings-backups"], res.overview);
      message.success(`Backup created (${formatBytes(res.backup.size_bytes)}).`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Backup failed.");
    },
  });

  const deleteBackupMutation = useMutation({
    mutationFn: (id: number) =>
      api<BackupsOverview>(`settings/backups/${id}`, { method: "DELETE" }),
    onSuccess: (res) => {
      queryClient.setQueryData(["settings-backups"], res);
      message.success("Backup deleted.");
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not delete backup.");
    },
  });

  function confirmDeleteBackup(rec: BackupRecordItem) {
    modal.confirm({
      title: "Delete backup archive?",
      icon: <ExclamationCircleOutlined />,
      content: `Permanently delete ${rec.filename} (${formatBytes(rec.size_bytes)}) from local storage?`,
      okText: "Delete backup",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => deleteBackupMutation.mutateAsync(rec.id),
    });
  }

  const usernameMutation = useMutation({
    mutationFn: (values: { username: string; current_password: string }) =>
      api<{ username: string }>("settings/account/username", {
        method: "POST",
        body: JSON.stringify(values),
      }),
    onSuccess: async (res) => {
      setUsernameSuccess(res.username);
      usernameForm.resetFields(["current_password"]);
      usernameForm.setFieldValue("username", res.username);
      queryClient.setQueryData<AccountInfo | undefined>(["settings-account"], (prev) =>
        prev ? { ...prev, username: res.username } : prev,
      );
      await queryClient.invalidateQueries({ queryKey: ["session"] });
      await queryClient.invalidateQueries({ queryKey: ["settings-account"] });
      message.success(`Username updated to ${res.username}.`);
    },
    onError: (err: Error) => {
      setUsernameSuccess(null);
      message.error(err.message || "Could not update username.");
    },
  });

  const passwordMutation = useMutation({
    mutationFn: (values: {
      current_password: string;
      new_password: string;
      confirm_password: string;
    }) =>
      api<{ ok: boolean; username: string }>("settings/account/password", {
        method: "POST",
        body: JSON.stringify(values),
      }),
    onSuccess: () => {
      setPasswordSuccess(true);
      passwordForm.resetFields();
      message.success("Password updated. Your session remains signed in.");
    },
    onError: (err: Error) => {
      setPasswordSuccess(false);
      message.error(err.message || "Could not update password.");
    },
  });

  const removeMutation = useMutation({
    mutationFn: () =>
      api<DemoDataRemoveResponse>("settings/demo-data/remove", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      }),
    onSuccess: async (res) => {
      setLastResult(res);
      const removedCodes = new Set(
        (demoStatus.data?.synthetic_proceedings ?? []).map((p) => p.code),
      );
      const currentRemembered = rememberedProceeding();
      if (currentRemembered && removedCodes.has(currentRemembered)) {
        try {
          localStorage.removeItem(LAST_PROCEEDING);
        } catch {
          /* ignore storage errors */
        }
      }
      queryClient.setQueryData(["demo-data-status"], res.status);
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      await queryClient.invalidateQueries({ queryKey: ["demo-data-status"] });
      message.success(
        `Removed ${res.removed_proceedings} demo proceeding(s) and ${res.removed_evidence} demo evidence item(s).`,
      );
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not remove demo data.");
    },
  });

  function selectSection(next: SectionKey) {
    setParams({ section: next }, { replace: false });
  }

  function confirmRemoveDemoData() {
    const st = demoStatus.data;
    if (!st || !st.has_demo_data) return;
    const codes = st.synthetic_proceedings.map((p) => p.code).join(", ");
    modal.confirm({
      title: "Remove synthetic demo data?",
      icon: <ExclamationCircleOutlined />,
      content: (
        <div>
          <p style={{ margin: "0 0 8px" }}>
            This permanently deletes all invented demo proceedings
            {codes ? ` (${codes})` : ""} and {st.synthetic_evidence_count} synthetic evidence item(s), along with their
            claims, drafts, citations, chronology, analysis, and binders.
          </p>
          <p style={{ margin: 0 }}>
            Your real proceedings ({st.real_proceedings_count}) and real evidence items ({st.real_evidence_count}) are
            not deleted.
          </p>
        </div>
      ),
      okText: "Remove demo data",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => removeMutation.mutateAsync(),
    });
  }

  const activeCode = rememberedProceeding();

  const left = (
    <>
      <PanelSection title="Settings">
        <ListRow
          selected={section === "account"}
          onClick={() => selectSection("account")}
          title={
            <span>
              <UserOutlined style={{ marginRight: 6 }} />
              Account
            </span>
          }
          trailing={account.data?.username}
        />
        <ListRow
          selected={section === "backups"}
          onClick={() => selectSection("backups")}
          title={
            <span>
              <CloudDownloadOutlined style={{ marginRight: 6 }} />
              Backups
            </span>
          }
          trailing={backups.data?.schedule.enabled ? "Auto" : "Manual"}
        />
        <ListRow
          selected={section === "ai-agents"}
          onClick={() => selectSection("ai-agents")}
          title={
            <span>
              <RobotOutlined style={{ marginRight: 6 }} />
              AI agents &amp; storage
            </span>
          }
          trailing={
            agentRuntime.data ? formatBytes(agentRuntime.data.storage.prunable_bytes) : undefined
          }
        />
        <ListRow
          selected={section === "demo-data"}
          onClick={() => selectSection("demo-data")}
          title={
            <span>
              <DatabaseOutlined style={{ marginRight: 6 }} />
              Demo data
            </span>
          }
          trailing={
            demoStatus.data?.has_demo_data
              ? `${demoStatus.data.synthetic_proceedings.length} demo`
              : "None"
          }
        />
        <ListRow
          selected={section === "general"}
          onClick={() => selectSection("general")}
          title={
            <span>
              <InfoCircleOutlined style={{ marginRight: 6 }} />
              General
            </span>
          }
          trailing={meta.data ? `v${meta.data.version}` : undefined}
        />
      </PanelSection>
      <PanelSection title="Other screens">
        <div style={{ padding: "6px 12px", display: "flex", flexDirection: "column", gap: 8, fontSize: 13 }}>
          <Link to="/health">
            <HeartOutlined style={{ marginRight: 6 }} />
            System health
          </Link>
          {activeCode && (
            <Link to={`/c/${activeCode}/ai`}>
              <RobotOutlined style={{ marginRight: 6 }} />
              AI &amp; Review ({activeCode})
            </Link>
          )}
        </div>
      </PanelSection>
    </>
  );

  const st = demoStatus.data;

  const sectionTitle =
    section === "account"
      ? "Settings · Account"
      : section === "backups"
        ? "Settings · Backups"
        : section === "ai-agents"
          ? "Settings · AI agents & storage"
          : section === "demo-data"
            ? "Settings · Demo data"
            : "Settings · General";

  const centre = (
    <>
      <Toolbar>
        <strong style={{ fontSize: 14 }}>{sectionTitle}</strong>
      </Toolbar>

      {section === "account" ? (
        <>
          <div className="settings-block">
            <h2>Username</h2>
            <p className="settings-lead">
              Change the username you use to sign in to this Cortex Case instance. Confirm with your current password.
            </p>
            {account.isPending ? (
              <Skeleton active paragraph={{ rows: 2 }} />
            ) : (
              <>
                <PropertyList labelWidth={170}>
                  <Prop label="Current username">{account.data?.username ?? "—"}</Prop>
                </PropertyList>
                <Form
                  name="change-username"
                  form={usernameForm}
                  layout="vertical"
                  className="settings-form"
                  style={{ marginTop: 12 }}
                  initialValues={{ username: account.data?.username ?? "" }}
                  onFinish={(vals) => usernameMutation.mutate(vals)}
                >
                  <Form.Item
                    label="New username"
                    name="username"
                    rules={[
                      { required: true, message: "Enter a username." },
                      {
                        pattern: /^[\w.@+-]{1,150}$/,
                        message: "Use letters, digits, or @/./+/-/_ only.",
                      },
                    ]}
                  >
                    <Input autoComplete="username" placeholder={account.data?.username} />
                  </Form.Item>
                  <Form.Item
                    label="Current password"
                    name="current_password"
                    rules={[{ required: true, message: "Enter your current password." }]}
                  >
                    <Input.Password autoComplete="current-password" />
                  </Form.Item>
                  <div className="settings-actions">
                    <Button
                      type="primary"
                      htmlType="submit"
                      icon={<UserOutlined />}
                      loading={usernameMutation.isPending}
                    >
                      Update username
                    </Button>
                  </div>
                </Form>
                {usernameSuccess && (
                  <div className="settings-status-line settings-status-ok" style={{ marginTop: 12 }}>
                    <CheckCircleFilled />
                    <span>Username updated to {usernameSuccess}.</span>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="settings-block">
            <h2>Password</h2>
            <p className="settings-lead">
              Update your sign-in password. Your current session stays signed in after changing your password.
            </p>
            <Form
              name="change-password"
              form={passwordForm}
              layout="vertical"
              className="settings-form"
              onFinish={(vals) => passwordMutation.mutate(vals)}
            >
              <Form.Item
                label="Current password"
                name="current_password"
                rules={[{ required: true, message: "Enter your current password." }]}
              >
                <Input.Password autoComplete="current-password" />
              </Form.Item>
              <Form.Item
                label="New password"
                name="new_password"
                rules={[
                  { required: true, message: "Enter a new password." },
                  { min: 8, message: "Use at least 8 characters." },
                ]}
              >
                <Input.Password autoComplete="new-password" />
              </Form.Item>
              <Form.Item
                label="Confirm new password"
                name="confirm_password"
                dependencies={["new_password"]}
                rules={[
                  { required: true, message: "Confirm your new password." },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue("new_password") === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error("Passwords do not match."));
                    },
                  }),
                ]}
              >
                <Input.Password autoComplete="new-password" />
              </Form.Item>
              <div className="settings-actions">
                <Button
                  type="primary"
                  htmlType="submit"
                  icon={<KeyOutlined />}
                  loading={passwordMutation.isPending}
                >
                  Update password
                </Button>
              </div>
            </Form>
            {passwordSuccess && (
              <div className="settings-status-line settings-status-ok" style={{ marginTop: 12 }}>
                <CheckCircleFilled />
                <span>Password updated.</span>
              </div>
            )}
          </div>
        </>
      ) : section === "backups" ? (
        <>
          <div className="settings-block">
            <h2>Automatic backups</h2>
            <p className="settings-lead">
              Schedule local backups of your PostgreSQL database and evidence vault. Oldest snapshots beyond your
              retention limit are pruned automatically.
            </p>
            {backups.isPending ? (
              <Skeleton active paragraph={{ rows: 3 }} />
            ) : backups.data ? (
              <>
                <div
                  className={`settings-status-line ${
                    backups.data.schedule.enabled ? "settings-status-ok" : "settings-status-warn"
                  }`}
                >
                  {backups.data.schedule.enabled ? (
                    <>
                      <CheckCircleFilled />
                      <span>
                        Automatic backups are on ({backups.data.schedule.frequency === "6h"
                          ? "every 6 hours"
                          : backups.data.schedule.frequency}
                        , keeping last {backups.data.schedule.retention_count}).
                      </span>
                    </>
                  ) : (
                    <>
                      <WarningFilled />
                      <span>Automatic backups are off. Run a manual backup below or turn on a schedule.</span>
                    </>
                  )}
                </div>

                <div className="settings-backup-controls">
                  <label className="settings-control-row">
                    <span>Enable automatic backups</span>
                    <Switch checked={schedEnabled} onChange={setSchedEnabled} aria-label="Enable automatic backups" />
                  </label>
                  <label className="settings-control-row">
                    <span>Frequency</span>
                    <Select
                      value={schedFreq}
                      onChange={setSchedFreq}
                      style={{ width: 180 }}
                      options={[
                        { value: "6h", label: "Every 6 hours" },
                        { value: "daily", label: "Daily" },
                        { value: "weekly", label: "Weekly" },
                      ]}
                    />
                  </label>
                  <label className="settings-control-row">
                    <span>Keep last snapshots</span>
                    <InputNumber
                      min={1}
                      max={90}
                      value={schedKeep}
                      onChange={(v) => setSchedKeep(typeof v === "number" ? v : 7)}
                      style={{ width: 96 }}
                    />
                  </label>
                  <Checkbox checked={schedVault} onChange={(e) => setSchedVault(e.target.checked)}>
                    Include evidence vault files (recommended)
                  </Checkbox>
                  <div style={{ marginTop: 4 }}>
                    <label htmlFor="backup-dir-input" style={{ display: "block", fontSize: 13, fontWeight: 500, marginBottom: 4 }}>
                      Backup folder (leave blank for default: {backups.data.default_storage_dir})
                    </label>
                    <Input
                      id="backup-dir-input"
                      value={schedDir}
                      onChange={(e) => setSchedDir(e.target.value)}
                      placeholder={backups.data.default_storage_dir}
                    />
                    <p className="settings-note">
                      In Docker, <code>/backups</code> maps to <code>BACKUP_HOST_DIR</code> from <code>.env</code>{" "}
                      (default <code>./backups</code>). Set <code>BACKUP_HOST_DIR=/Volumes/YourDisk/cortex-backups</code>{" "}
                      in <code>.env</code> to write directly to another disk.
                    </p>
                  </div>
                </div>

                <div className="settings-actions">
                  <Button
                    type="primary"
                    icon={<SaveOutlined />}
                    loading={saveScheduleMutation.isPending}
                    onClick={() => saveScheduleMutation.mutate()}
                  >
                    Save schedule
                  </Button>
                  {backups.data.free_gb !== null && (
                    <span className="settings-proc-meta">
                      {backups.data.free_gb} GB free in {backups.data.storage_dir}
                    </span>
                  )}
                </div>
              </>
            ) : (
              <div className="warn-line">Could not load backup settings.</div>
            )}
          </div>

          <div className="settings-block">
            <h2>Snapshots</h2>
            <p className="settings-lead">
              Create a full backup now or download a saved snapshot (.tar.gz) to copy to encrypted offline storage.
            </p>
            <div className="settings-actions" style={{ marginTop: 0, marginBottom: 14 }}>
              <Button
                type="primary"
                icon={<CloudDownloadOutlined />}
                loading={runBackupMutation.isPending}
                onClick={() => runBackupMutation.mutate()}
              >
                Back up now
              </Button>
            </div>

            {backups.isPending ? (
              <Skeleton active paragraph={{ rows: 3 }} />
            ) : backups.data && backups.data.backups.length > 0 ? (
              <ul className="settings-proc-list" aria-label="Saved backup snapshots">
                {backups.data.backups.map((b) => (
                  <li
                    key={b.id}
                    className="settings-backup-row"
                    {...rowMenu.bind(() =>
                      backupMenuItems(b, { remove: () => confirmDeleteBackup(b), copy, busy: deleteBackupMutation.isPending }),
                    )}
                  >
                    <div className="settings-backup-main">
                      <strong>{b.stamp}</strong>
                      <span className="settings-proc-meta">
                        {b.status === "ok" ? (
                          <>
                            <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 4 }} />
                            Completed
                          </>
                        ) : (
                          <>
                            <WarningFilled style={{ color: "var(--warn, #9a6700)", marginRight: 4 }} />
                            Failed
                          </>
                        )}
                        {" · "}
                        {b.trigger === "scheduled" ? "Scheduled" : "Manual"}
                        {" · "}
                        {b.include_vault ? "DB + vault" : "DB only"}
                        {b.size_bytes > 0 ? ` · ${formatBytes(b.size_bytes)}` : ""}
                      </span>
                      {b.sha256 && (
                        <span className="settings-proc-meta" style={{ fontFamily: "var(--font-mono, monospace)" }}>
                          sha256: {b.sha256.slice(0, 12)}…
                        </span>
                      )}
                      {b.status === "failed" && b.detail && (
                        <div className="warn-line" style={{ marginTop: 4 }}>{b.detail}</div>
                      )}
                    </div>
                    <div className="settings-backup-actions">
                      {b.status === "ok" && b.available && (
                        <a
                          href={`/api/settings/backups/${b.id}/download`}
                          download={b.filename}
                          className="settings-download-link"
                        >
                          <DownloadOutlined style={{ marginRight: 4 }} />
                          Download
                        </a>
                      )}
                      <Button
                        size="small"
                        danger
                        type="text"
                        icon={<DeleteOutlined />}
                        loading={deleteBackupMutation.isPending}
                        onClick={() => confirmDeleteBackup(b)}
                      >
                        Delete
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="settings-proc-meta">No backups created yet.</p>
            )}
          </div>
        </>
      ) : section === "ai-agents" ? (
        <AgentRuntimeCentre data={agentRuntime.data} isPending={agentRuntime.isPending} />
      ) : section === "demo-data" ? (
        <div className="settings-block">
          <h2>Synthetic demo data</h2>
          <p className="settings-lead">
            Invented proceedings and evidence are installed so you can explore Cortex Case without using real files.
            When you are ready to work with your own cases, you can remove all synthetic demo data here.
          </p>

          {demoStatus.isPending ? (
            <Skeleton active paragraph={{ rows: 3 }} />
          ) : st ? (
            <>
              <div
                className={`settings-status-line ${
                  st.has_demo_data ? "settings-status-warn" : "settings-status-ok"
                }`}
              >
                {st.has_demo_data ? (
                  <>
                    <WarningFilled />
                    <span>
                      Synthetic demo data is present ({st.synthetic_proceedings.length} proceeding
                      {st.synthetic_proceedings.length === 1 ? "" : "s"}, {st.synthetic_evidence_count} evidence item
                      {st.synthetic_evidence_count === 1 ? "" : "s"}).
                    </span>
                  </>
                ) : (
                  <>
                    <CheckCircleFilled />
                    <span>No synthetic demo data is present.</span>
                  </>
                )}
              </div>

              <PropertyList labelWidth={170}>
                <Prop label="Demo proceedings">{st.synthetic_proceedings.length}</Prop>
                <Prop label="Demo evidence items">{st.synthetic_evidence_count}</Prop>
                <Prop label="Real proceedings kept">{st.real_proceedings_count}</Prop>
                <Prop label="Real evidence items kept">{st.real_evidence_count}</Prop>
              </PropertyList>

              {st.synthetic_proceedings.length > 0 && (
                <ul className="settings-proc-list" aria-label="Synthetic demo proceedings">
                  {st.synthetic_proceedings.map((p) => (
                    <li key={p.code} {...rowMenu.bind(() => demoProceedingMenuItems(p.code, { open: () => navigate(`/c/${p.code}`), copy }))}>
                      <RefLink to={`/c/${p.code}`}>{p.code}</RefLink>
                      <span>{p.title}</span>
                      <span className="settings-proc-meta">{p.court_file_number}</span>
                    </li>
                  ))}
                </ul>
              )}

              {st.has_demo_data && (
                <div className="warn-line" role="note">
                  Removing demo data permanently deletes the invented proceedings listed above and their synthetic
                  files. Any real proceedings and real evidence items you imported remain untouched.
                </div>
              )}

              <div className="settings-actions">
                <Button
                  danger
                  type="primary"
                  icon={<DeleteOutlined />}
                  disabled={!st.has_demo_data}
                  loading={removeMutation.isPending}
                  onClick={confirmRemoveDemoData}
                >
                  Remove demo data
                </Button>
                {!st.has_demo_data && (
                  <span className="settings-proc-meta">Nothing to remove.</span>
                )}
              </div>

              {lastResult && (
                <div style={{ marginTop: 16 }}>
                  <div className="settings-status-line settings-status-ok">
                    <CheckCircleFilled />
                    <span>
                      Removed {lastResult.removed_proceedings} demo proceeding(s) and {lastResult.removed_evidence} demo
                      evidence item(s).
                    </span>
                  </div>
                  {lastResult.summary.length > 0 && (
                    <ul className="settings-result-list">
                      {lastResult.summary.map((line, idx) => (
                        <li key={idx}>{line}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="warn-line">Could not load demo data status.</div>
          )}
        </div>
      ) : (
        <>
          <div className="settings-block">
            <h2>Application</h2>
            <p className="settings-lead">
              Local-first installation details for this Cortex Case instance.
            </p>
            {meta.isPending ? (
              <Skeleton active paragraph={{ rows: 3 }} />
            ) : meta.data ? (
              <PropertyList labelWidth={170}>
                <Prop label="Product">Cortex Case</Prop>
                <Prop label="Version">{meta.data.version}</Prop>
                <Prop label="Edition">{meta.data.edition}</Prop>
                <Prop label="API version">{meta.data.api_version}</Prop>
                <Prop label="Database schema">
                  <span>
                    {meta.data.schema.status === "up_to_date" ? (
                      <>
                        <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 6 }} />
                        Up to date
                      </>
                    ) : (
                      <>
                        <WarningFilled style={{ color: "var(--warn, #9a6700)", marginRight: 6 }} />
                        {meta.data.schema.status}
                      </>
                    )}
                    {meta.data.schema.fingerprint ? ` (${meta.data.schema.fingerprint})` : ""}
                  </span>
                </Prop>
              </PropertyList>
            ) : (
              <div className="warn-line">Could not load application metadata.</div>
            )}
          </div>

          <div className="settings-block">
            <h2>Manual update</h2>
            <p className="settings-lead">
              Run <code>scripts/update.sh</code> from the repository folder to update safely. It stops the app, takes
              an automatic database restore point before any migration, verifies the result, and rolls back
              automatically if anything fails.
            </p>
            <PropertyList labelWidth={170}>
              <Prop label="Production stack">
                <code>scripts/update.sh --pull</code>
              </Prop>
              <Prop label="Local dev stack">
                <code>scripts/update.sh --dev --pull</code>
              </Prop>
              <Prop label="Check only (no changes)">
                <code>scripts/update.sh --check</code>
              </Prop>
            </PropertyList>

            <h3 style={{ fontSize: 14, fontWeight: 600, margin: "16px 0 6px" }}>Recent database upgrades</h3>
            {updates.isPending ? (
              <Skeleton active paragraph={{ rows: 2 }} />
            ) : updates.data && updates.data.history.length > 0 ? (
              <ul className="settings-proc-list" aria-label="Database upgrade history">
                {updates.data.history.map((u) => (
                  <li key={u.id}>
                    <strong>
                      {u.from_version || "?"} → {u.to_version}
                    </strong>
                    <span className="settings-proc-meta">
                      {u.status} · {formatDateTime(u.started_at)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="settings-proc-meta">No database upgrades recorded yet.</p>
            )}
          </div>
        </>
      )}
    </>
  );

  const right =
    section === "account" ? (
      <PanelSection title="Account security">
        <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
          <p style={{ margin: "0 0 10px" }}>
            Your current password is required before changing either your username or your password.
          </p>
          <p style={{ margin: "0 0 10px" }}>
            Changing your username keeps all of your proceedings, notes, drafts, and audit records linked to your
            account.
          </p>
          <p className="settings-note">
            Passwords are checked against Django&apos;s password strength rules and stored using salted hashes.
          </p>
        </div>
      </PanelSection>
    ) : section === "backups" ? (
      <PanelSection title="What is inside a backup">
        <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
          <p style={{ margin: "0 0 10px" }}>
            Each snapshot is a single <code>.tar.gz</code> archive containing <code>db.dump</code> (PostgreSQL
            custom-format dump), <code>vault.tar</code> (your read-only evidence blobs, when included), and{" "}
            <code>manifest.json</code> with SHA-256 checksums.
          </p>
          <p style={{ margin: "0 0 10px" }}>
            Your <code>.env</code> secrets file is never included in backups. Keep downloaded backups on encrypted
            storage and keep an off-machine copy.
          </p>
          <p className="settings-note">
            To restore from a backup archive on the host, unpack it and run <code>scripts/restore.sh &lt;dir&gt;</code>.
          </p>
        </div>
      </PanelSection>
    ) : section === "ai-agents" ? (
      <AgentRuntimeRight specs={agentRuntime.data?.cli_specs ?? []} />
    ) : (
      <PanelSection title="How demo data works">
        <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
          <p style={{ margin: "0 0 10px" }}>
            Synthetic proceedings (such as <strong>C1</strong>, <strong>C2</strong>, and <strong>C3</strong>) and their
            invented evidence items are flagged as synthetic in the database.
          </p>
          <p style={{ margin: "0 0 10px" }}>
            Removing demo data deletes only flagged synthetic records. If you imported a real file while viewing a demo
            proceeding, the file stays in your vault and its link to the demo proceeding is detached.
          </p>
          <p className="settings-note">
            To reload synthetic demo data later from the command line:
            <br />
            <code>docker compose -f apps/legal/server/compose.yaml exec app python manage.py seed_demo</code>
          </p>
        </div>
      </PanelSection>
    );

  return (
    <Workspace
      id="settings"
      left={{ title: "Settings", content: left }}
      right={{ title: "Notes", content: right }}
    >
      {centre}
      {rowMenu.menu}
    </Workspace>
  );
}
