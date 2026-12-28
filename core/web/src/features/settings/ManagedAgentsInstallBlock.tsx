import {
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  KeyOutlined,
  LoginOutlined,
  LogoutOutlined,
  ReloadOutlined,
  RollbackOutlined,
  WarningFilled,
} from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Space, Spin } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { confinementBadgeLabel } from "../ai/agentRuns";
import { AiKeyField } from "./AiKeyField";
import { GeminiKeyNote } from "./GeminiKeyNote";
import type { AgentRegistryEntry, ManagedAgentId } from "../ai/types";

interface RegistryResponse {
  agents: AgentRegistryEntry[];
}

export function ManagedAgentsInstallBlock() {
  const { message, modal } = AntApp.useApp();
  const qc = useQueryClient();
  const [apiKeyOpen, setApiKeyOpen] = useState<string | null>(null);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [codeDraft, setCodeDraft] = useState<Record<string, string>>({});

  const registry = useQuery({
    queryKey: ["ai-agent-registry"],
    queryFn: () => api<RegistryResponse>("ai/agents/registry"),
    refetchInterval: (q) => {
      const list = q.state.data?.agents ?? [];
      const busy = list.some(
        (a) => a.install_state?.status === "installing" || a.login_session?.status === "pending",
      );
      return busy ? 1500 : false;
    },
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["ai-agent-registry"] });
    qc.invalidateQueries({ queryKey: ["settings-ai-agents"] });
  };

  const installMut = useMutation({
    mutationFn: (agentId: ManagedAgentId) =>
      api(`ai/agents/${agentId}/install`, { method: "POST" }),
    onSuccess: () => {
      refresh();
      message.info("Download started. This runs in Cortex Case's isolated folder.");
    },
    onError: (err: Error) => message.error(err.message || "Could not start install."),
  });

  const versionMut = useMutation({
    mutationFn: ({ agentId, version }: { agentId: ManagedAgentId; version: string }) =>
      api(`ai/agents/${agentId}/version`, { method: "POST", body: JSON.stringify({ version }) }),
    onSuccess: (_res, { version }) => {
      refresh();
      message.success(`New runs now use v${version}.`);
    },
    onError: (err: Error) => {
      refresh();
      message.error(err.message || "Could not switch version.");
    },
  });

  const uninstallMut = useMutation({
    mutationFn: (agentId: ManagedAgentId) =>
      api(`ai/agents/${agentId}/install`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      message.success("Removed app-managed CLI copy.");
    },
    onError: (err: Error) => message.error(err.message || "Could not remove CLI."),
  });

  const loginMut = useMutation({
    mutationFn: ({ agentId, apiKey }: { agentId: ManagedAgentId; apiKey?: string }) =>
      api(`ai/agents/${agentId}/login`, {
        method: "POST",
        body: JSON.stringify(apiKey ? { api_key: apiKey } : {}),
      }),
    onSuccess: (_res, vars) => {
      if (vars.apiKey) {
        setApiKeyDraft("");
        setApiKeyOpen(null);
        message.success("Saved API key into Cortex Case's isolated agent folder.");
      }
      refresh();
    },
    onError: (err: Error) => message.error(err.message || "Sign-in could not start."),
  });

  const submitCodeMut = useMutation({
    mutationFn: ({ agentId, code }: { agentId: ManagedAgentId; code: string }) =>
      api(`ai/agents/${agentId}/login/code`, {
        method: "POST",
        body: JSON.stringify({ code }),
      }),
    onSuccess: (_res, vars) => {
      setCodeDraft((prev) => ({ ...prev, [vars.agentId]: "" }));
      refresh();
    },
    onError: (err: Error) => message.error(err.message || "Could not submit code."),
  });

  const cancelLoginMut = useMutation({
    mutationFn: (agentId: ManagedAgentId) =>
      api(`ai/agents/${agentId}/login/cancel`, { method: "POST" }),
    onSuccess: refresh,
  });

  const logoutMut = useMutation({
    mutationFn: (agentId: ManagedAgentId) =>
      api(`ai/agents/${agentId}/logout`, { method: "POST" }),
    onSuccess: () => {
      refresh();
      message.success("Signed out of Cortex Case's isolated agent profile.");
    },
    onError: (err: Error) => message.error(err.message || "Sign-out failed."),
  });

  const copyText = (text: string, label: string) => {
    navigator.clipboard?.writeText(text).then(
      () => message.success(`Copied ${label}.`),
      () => message.info(text),
    );
  };

  const agents = registry.data?.agents ?? [];

  /** Installed and signed in (or with a key), your own copy, or nothing yet. */
  function state(a: AgentRegistryEntry): { tone: "ok" | "warn" | "info" | "neutral"; word: string; line: string } {
    if (!a.managed_installed) {
      return a.available
        ? { tone: "info", word: "Your own copy found", line: a.system_version ? `Version ${a.system_version}` : "On this computer" }
        : { tone: "neutral", word: "Not installed", line: "Installs a separate copy, just for this app." };
    }
    const version = a.installed_version ? ` · version ${a.installed_version}` : "";
    if (a.auth?.signed_in) return { tone: "ok", word: "Ready", line: `${a.auth.detail || "Signed in"}${version}` };
    if (a.key?.source === "saved") return { tone: "ok", word: "Ready", line: `API key saved${version}` };
    if (a.has_api_key) return { tone: "ok", word: "Ready", line: `API key set${version}` };
    return a.can_sign_in === false
      ? { tone: "warn", word: "API key needed", line: `Installed${version}` }
      : { tone: "warn", word: "Not signed in", line: `Installed${version}` };
  }

  function menu(a: AgentRegistryEntry): ContextMenuItem[] {
    const installing = a.install_state?.status === "installing";
    const signedIn = Boolean(a.auth?.signed_in);
    const old = a.kept_versions?.[0];
    const items: ContextMenuItem[] = [];
    if (a.managed_installed && a.can_install_in_app && !a.up_to_date)
      items.push({
        key: "update",
        label: a.up_to_date === false ? `Update to v${a.pinned_version}` : "Update",
        icon: <DownloadOutlined />,
        disabled: installing || installMut.isPending,
        reason: "Busy",
        onSelect: () => installMut.mutate(a.id),
      });
    if (a.managed_installed && old)
      items.push({
        key: "version",
        label: `Use v${old} again…`,
        icon: <RollbackOutlined />,
        disabled: installing || versionMut.isPending,
        reason: "Busy",
        onSelect: () =>
          void modal.confirm({
            title: `Use v${old} again?`,
            content: `v${a.installed_version} stays on this computer, so you can switch back. A run under way is not affected.`,
            okText: `Use v${old}`,
            onOk: () => versionMut.mutateAsync({ agentId: a.id, version: old }).catch(() => undefined),
          }),
      });
    if ((a.available && a.key) || (a.managed_installed && a.id === "codex" && !signedIn))
      items.push({ key: "key", label: "API key…", icon: <KeyOutlined />, onSelect: () => setApiKeyOpen(a.id) });
    if (a.managed_installed && signedIn)
      items.push({
        key: "sign-out",
        label: "Sign out",
        icon: <LogoutOutlined />,
        disabled: logoutMut.isPending,
        reason: "Busy",
        onSelect: () => logoutMut.mutate(a.id),
      });
    if (a.managed_installed)
      items.push({
        key: "remove",
        label: "Remove",
        icon: <DeleteOutlined />,
        danger: true,
        disabled: installing || uninstallMut.isPending,
        reason: "Busy",
        onSelect: () => uninstallMut.mutate(a.id),
      });
    return [
      ...items,
      ...(items.length ? [{ type: "divider" as const }] : []),
      { key: "refresh", label: "Check again", icon: <ReloadOutlined />, onSelect: refresh },
    ];
  }

  return (
    <div className="set-gap">
      {registry.isPending && <Spin size="small" />}
      <ul className="settings-proc-list" aria-label="Command-line agents">
        {agents.map((a) => {
          const installing = a.install_state?.status === "installing";
          const installErr = a.install_state?.status === "error" ? a.install_state.message : null;
          const login = a.login_session;
          const loginPending = login?.status === "pending";
          const signedIn = Boolean(a.auth?.signed_in);
          const confinement = a.enforcement.case_tools_only;
          const now = state(a);
          const canSignIn = a.managed_installed && !signedIn && a.can_install_in_app && a.can_sign_in !== false;
          return (
            <li key={a.id} className="settings-backup-row">
              <div className="settings-backup-main">
                <span className="set-name">
                  <strong>{a.display_name}</strong>
                  <StatusChip tone={now.tone}>{now.word}</StatusChip>
                </span>
                <span className="settings-proc-meta">
                  {now.line} · {confinementBadgeLabel(confinement.enforced_by)}
                </span>
              </div>
              <div className="settings-backup-actions">
                {a.can_install_in_app && !a.managed_installed && (
                  <Button
                    icon={<DownloadOutlined />}
                    loading={installing || (installMut.isPending && installMut.variables === a.id)}
                    onClick={() => installMut.mutate(a.id)}
                  >
                    Install
                  </Button>
                )}
                {canSignIn && (
                  <Button
                    icon={<LoginOutlined />}
                    loading={loginPending || (loginMut.isPending && loginMut.variables?.agentId === a.id)}
                    onClick={() => loginMut.mutate({ agentId: a.id })}
                  >
                    Sign in
                  </Button>
                )}
                <MoreMenu label={`More actions for ${a.display_name}`} items={menu(a)} />
              </div>
              <div className="settings-row-below set-agent-more">
              {installing && (
                <div className="settings-note">
                  <Spin size="small" /> {a.install_state?.message || "Downloading…"}
                </div>
              )}

              {installErr && (
                <Alert type="error" showIcon title="Install failed" description={installErr} />
              )}

              {!confinement.enforced && (
                <div className="settings-note set-mark-line">
                  <WarningFilled className="set-mark-warn" aria-hidden /> {confinement.detail}
                </div>
              )}

              {apiKeyOpen === a.id && a.key && (
                <>
                  <AiKeyField
                    name={a.display_name}
                    path={`ai/agents/${a.id}/key`}
                    state={a.key}
                    onChanged={refresh}
                    onClose={() => setApiKeyOpen(null)}
                  />
                  {a.key.can_save && a.can_sign_in !== false && (
                    <div className="settings-note">
                      With a key, runs use it and are billed to it, even if you are also signed in.
                    </div>
                  )}
                  {a.id === "gemini" && <GeminiKeyNote />}
                </>
              )}

              {/* Where there is no password store to use, Codex can keep a key in its own folder. */}
              {apiKeyOpen === a.id && a.id === "codex" && a.managed_installed && !signedIn && !a.key?.can_save && (
                <Space.Compact className="set-key">
                  <Input.Password
                    size="small"
                    placeholder="Paste OpenAI API key (stored in Cortex Case's Codex home)"
                    value={apiKeyDraft}
                    onChange={(e) => setApiKeyDraft(e.target.value)}
                  />
                  <Button
                    size="small"
                    type="primary"
                    disabled={!apiKeyDraft.trim()}
                    loading={loginMut.isPending}
                    onClick={() => loginMut.mutate({ agentId: a.id, apiKey: apiKeyDraft.trim() })}
                  >
                    Save
                  </Button>
                </Space.Compact>
              )}

              {loginPending && (
                <Alert
                  type="info"
                  showIcon
                  title={`Complete ${a.display_name} sign-in in your browser`}
                  description={
                    <div className="set-agent-more">
                      {login.verification_url && (
                        <Space size={8} wrap>
                          <a href={login.verification_url} target="_blank" rel="noreferrer">
                            {login.verification_url}
                          </a>
                          <Button
                            icon={<CopyOutlined />}
                            onClick={() => copyText(login.verification_url!, "link")}
                          >
                            Copy link
                          </Button>
                        </Space>
                      )}
                      {login.user_code && (
                        <Space size={8} align="center">
                          <span>One-time code:</span>
                          <code className="set-code">{login.user_code}</code>
                          <Button
                            icon={<CopyOutlined />}
                            onClick={() => copyText(login.user_code!, "code")}
                          >
                            Copy code
                          </Button>
                        </Space>
                      )}
                      {login.accepts_code && (
                        <Space.Compact>
                          <Input
                            placeholder="If the browser shows a code, paste it here"
                            value={codeDraft[a.id] ?? ""}
                            onChange={(e) => setCodeDraft((prev) => ({ ...prev, [a.id]: e.target.value }))}
                          />
                          <Button
                            type="primary"
                            disabled={!(codeDraft[a.id] ?? "").trim()}
                            loading={submitCodeMut.isPending}
                            onClick={() => submitCodeMut.mutate({ agentId: a.id, code: (codeDraft[a.id] ?? "").trim() })}
                          >
                            Submit code
                          </Button>
                        </Space.Compact>
                      )}
                      <div>
                        <Button size="small" onClick={() => cancelLoginMut.mutate(a.id)}>
                          Cancel sign-in
                        </Button>
                      </div>
                    </div>
                  }
                />
              )}

              {login?.status === "error" && login.message && (
                <Alert type="error" showIcon title="Sign-in did not complete" description={login.message} />
              )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
