import {
  CheckCircleFilled,
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  KeyOutlined,
  LoginOutlined,
  LogoutOutlined,
  ReloadOutlined,
  WarningFilled,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Space, Spin, Tag } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { confinementBadgeLabel } from "../ai/agentRuns";
import type { AgentRegistryEntry, ManagedAgentId } from "../ai/types";

interface RegistryResponse {
  agents: AgentRegistryEntry[];
}

export function ManagedAgentsInstallBlock() {
  const { message } = AntApp.useApp();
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

  return (
    <div className="settings-block">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
        <h2 style={{ margin: 0 }}>Managed agent CLIs (isolated)</h2>
        <Button size="small" icon={<ReloadOutlined />} loading={registry.isFetching} onClick={refresh}>
          Refresh
        </Button>
      </div>
      <p className="settings-lead">
        Download and sign in to Codex CLI and Claude Code directly inside Cortex Case. Binaries and sign-ins are kept
        in Cortex Case&apos;s own agent folder, completely separate from any CLIs already installed on your computer.
      </p>

      {registry.isPending && <Spin size="small" />}

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {agents.map((a) => {
          const installing = a.install_state?.status === "installing";
          const installErr = a.install_state?.status === "error" ? a.install_state.message : null;
          const login = a.login_session;
          const loginPending = login?.status === "pending";
          const signedIn = Boolean(a.auth?.signed_in);
          const confinement = a.enforcement.case_tools_only;

          return (
            <div
              key={a.id}
              style={{
                border: "1px solid var(--border, #2e3440)",
                borderRadius: 8,
                padding: 14,
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <Space size={8} wrap>
                  <strong>{a.display_name}</strong>
                  {a.managed_installed ? (
                    <Tag color="green">
                      <CheckCircleFilled /> Installed in app{a.installed_version ? ` · v${a.installed_version}` : ""}
                    </Tag>
                  ) : a.available ? (
                    <Tag color="blue">System binary only</Tag>
                  ) : (
                    <Tag>Not installed</Tag>
                  )}
                  <Tag color={confinement.enforced ? "cyan" : "red"}>
                    {confinementBadgeLabel(confinement.enforced_by)}
                  </Tag>
                  {a.managed_installed && (
                    <Tag color={signedIn ? "green" : "orange"}>
                      {signedIn ? (a.auth?.detail || "Signed in") : "Not signed in"}
                    </Tag>
                  )}
                </Space>

                <Space size={6} wrap>
                  {a.can_install_in_app && (
                    <Button
                      size="small"
                      type={a.managed_installed ? "default" : "primary"}
                      icon={<DownloadOutlined />}
                      loading={installing || (installMut.isPending && installMut.variables === a.id)}
                      onClick={() => installMut.mutate(a.id)}
                    >
                      {a.managed_installed ? "Update" : "Download & install"}
                    </Button>
                  )}
                  {a.managed_installed && !signedIn && a.can_install_in_app && (
                    <Button
                      size="small"
                      type="primary"
                      icon={<LoginOutlined />}
                      loading={loginPending || (loginMut.isPending && loginMut.variables?.agentId === a.id)}
                      onClick={() => loginMut.mutate({ agentId: a.id })}
                    >
                      Sign in
                    </Button>
                  )}
                  {a.managed_installed && a.id === "codex" && !signedIn && (
                    <Button
                      size="small"
                      icon={<KeyOutlined />}
                      onClick={() => setApiKeyOpen(apiKeyOpen === a.id ? null : a.id)}
                    >
                      API key
                    </Button>
                  )}
                  {a.managed_installed && signedIn && (
                    <Button
                      size="small"
                      icon={<LogoutOutlined />}
                      loading={logoutMut.isPending && logoutMut.variables === a.id}
                      onClick={() => logoutMut.mutate(a.id)}
                    >
                      Sign out
                    </Button>
                  )}
                  {a.managed_installed && (
                    <Button
                      size="small"
                      danger
                      icon={<DeleteOutlined />}
                      disabled={installing}
                      loading={uninstallMut.isPending && uninstallMut.variables === a.id}
                      onClick={() => uninstallMut.mutate(a.id)}
                    >
                      Remove
                    </Button>
                  )}
                </Space>
              </div>

              {installing && (
                <div className="settings-note">
                  <Spin size="small" style={{ marginRight: 8 }} />
                  {a.install_state?.message || "Downloading…"}
                </div>
              )}

              {installErr && (
                <Alert type="error" showIcon message="Install failed" description={installErr} />
              )}

              {!confinement.enforced && (
                <div className="settings-note" style={{ color: "var(--warn, #d97706)" }}>
                  <WarningFilled /> {confinement.detail}
                </div>
              )}

              {apiKeyOpen === a.id && (
                <Space.Compact style={{ maxWidth: 480 }}>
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
                  message={`Complete ${a.display_name} sign-in in your browser`}
                  description={
                    <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 4 }}>
                      {login.verification_url && (
                        <Space size={8} wrap>
                          <a href={login.verification_url} target="_blank" rel="noreferrer">
                            {login.verification_url}
                          </a>
                          <Button
                            size="small"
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
                          <code style={{ fontSize: 16, fontWeight: 700, letterSpacing: 1 }}>{login.user_code}</code>
                          <Button
                            size="small"
                            icon={<CopyOutlined />}
                            onClick={() => copyText(login.user_code!, "code")}
                          >
                            Copy code
                          </Button>
                        </Space>
                      )}
                      {login.accepts_code && (
                        <Space.Compact style={{ maxWidth: 420 }}>
                          <Input
                            size="small"
                            placeholder="If the browser shows a code, paste it here"
                            value={codeDraft[a.id] ?? ""}
                            onChange={(e) => setCodeDraft((prev) => ({ ...prev, [a.id]: e.target.value }))}
                          />
                          <Button
                            size="small"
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
                <Alert type="error" showIcon message="Sign-in did not complete" description={login.message} />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
