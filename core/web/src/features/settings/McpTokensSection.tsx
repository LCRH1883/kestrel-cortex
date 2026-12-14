import {
  CheckCircleFilled,
  CopyOutlined,
  KeyOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select, Skeleton } from "antd";
import { useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import type { AiDestination, McpToken } from "../ai/types";

export function useMcpTokens(enabled: boolean) {
  return useQuery({
    queryKey: ["mcp-tokens"],
    queryFn: () => api<McpToken[]>("ai/mcp-tokens"),
    enabled,
  });
}

export function McpTokensCentre({
  data,
  isPending,
  error,
}: {
  data: McpToken[] | undefined;
  isPending: boolean;
  error?: Error | null;
}) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const copy = (text: string, what: string) => sharedCopy(message, text, what);

  const [showMint, setShowMint] = useState(false);
  const [name, setName] = useState("");
  const [destination, setDestination] = useState<AiDestination>("hosted_ai");
  const [proceedingCode, setProceedingCode] = useState<string>("");
  const [mintedToken, setMintedToken] = useState<string | null>(null);

  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });

  const mintMut = useMutation({
    mutationFn: () =>
      api<McpToken>("ai/mcp-tokens", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          destination,
          proceeding_code: proceedingCode || null,
        }),
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["mcp-tokens"] });
      setMintedToken(created.token ?? null);
      setShowMint(false);
      setName("");
      message.success(`Minted MCP token "${created.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not mint MCP token.");
    },
  });

  const revokeMut = useMutation({
    mutationFn: (id: number) => api<McpToken>(`ai/mcp-tokens/${id}/revoke`, { method: "POST" }),
    onSuccess: (revoked) => {
      queryClient.invalidateQueries({ queryKey: ["mcp-tokens"] });
      message.success(`Revoked MCP token "${revoked.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not revoke MCP token.");
    },
  });

  const tokens = data ?? [];
  const mcpUrl = `${window.location.origin}/mcp`;

  return (
    <div className="settings-block">
      <h2>MCP access tokens</h2>
      <p className="settings-lead">
        Mint revocable bearer tokens for external MCP clients (Claude Code, Codex, Hermes Agent) over Streamable HTTP (
        <code>{mcpUrl}</code>) or local stdio. Every token declares whether excerpts may leave this machine.
      </p>

      <div className="settings-actions" style={{ marginTop: 0, marginBottom: 14 }}>
        <Button type="primary" icon={<KeyOutlined />} onClick={() => setShowMint((v) => !v)}>
          {showMint ? "Cancel" : "Mint token"}
        </Button>
      </div>

      {error && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 14 }}
          message="Could not load MCP tokens"
          description={error.message}
        />
      )}

      {mintedToken && (
        <Alert
          type="success"
          showIcon
          closable
          onClose={() => setMintedToken(null)}
          style={{ marginBottom: 14 }}
          message="Copy this token now — it is shown once"
          description={
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
              <code style={{ wordBreak: "break-all", fontSize: 12 }}>{mintedToken}</code>
              <Button size="small" icon={<CopyOutlined />} onClick={() => copy(mintedToken, "MCP token")}>
                Copy
              </Button>
            </div>
          }
        />
      )}

      {showMint && (
        <div className="settings-backup-controls" style={{ marginBottom: 16, paddingBottom: 14, borderBottom: "1px solid var(--border)" }}>
          <div>
            <label className="settings-field-label" htmlFor="mcp-tok-name">Token name</label>
            <Input
              id="mcp-tok-name"
              placeholder="Token label"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <label className="settings-field-label" htmlFor="mcp-tok-dest">Recipient destination</label>
            <Select
              id="mcp-tok-dest"
              style={{ width: "100%" }}
              value={destination}
              onChange={setDestination}
              options={[
                { value: "hosted_ai", label: "hosted_ai (Claude Code / Codex / cloud LLM)" },
                { value: "local_ai", label: "local_ai (local on-machine model only)" },
              ]}
            />
          </div>
          <div>
            <label className="settings-field-label" htmlFor="mcp-tok-proc">Proceeding scope</label>
            <Select
              id="mcp-tok-proc"
              style={{ width: "100%" }}
              value={proceedingCode}
              onChange={setProceedingCode}
              options={[
                { value: "", label: "All proceedings (caller specifies proceeding)" },
                ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} — ${p.title}` })),
              ]}
            />
          </div>
          <div className="settings-actions" style={{ marginTop: 4 }}>
            <Button
              type="primary"
              disabled={!name.trim()}
              loading={mintMut.isPending}
              onClick={() => mintMut.mutate()}
            >
              Mint token
            </Button>
            <Button onClick={() => setShowMint(false)}>Cancel</Button>
          </div>
        </div>
      )}

      {isPending ? (
        <Skeleton active paragraph={{ rows: 3 }} />
      ) : error ? null : tokens.length === 0 ? (
        <p className="settings-proc-meta">No MCP tokens minted yet.</p>
      ) : (
        <ul className="settings-proc-list" aria-label="MCP access tokens">
          {tokens.map((t) => (
            <li key={t.id} className="settings-backup-row">
              <div className="settings-backup-main">
                <div>
                  <strong>{t.name}</strong>{" "}
                  <span className="settings-proc-meta">
                    {t.destination} · {t.proceeding ? `Pinned to ${t.proceeding}` : "All proceedings"}
                  </span>
                </div>
                <span className="settings-proc-meta">
                  {t.active ? (
                    <>
                      <CheckCircleFilled style={{ color: "var(--ok, #1a7f37)", marginRight: 4 }} />
                      Active
                    </>
                  ) : (
                    "Revoked"
                  )}
                  {" · "}
                  Created {formatDateTime(t.created_at)}
                  {t.last_used_at ? ` · Last used ${formatDateTime(t.last_used_at)}` : " · Never used"}
                </span>
              </div>
              <div className="settings-backup-actions">
                {t.active && (
                  <Button
                    size="small"
                    danger
                    type="text"
                    icon={<StopOutlined />}
                    loading={revokeMut.isPending}
                    onClick={() => revokeMut.mutate(t.id)}
                  >
                    Revoke
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function McpTokensRight() {
  const mcpUrl = `${window.location.origin}/mcp`;
  return (
    <PanelSection title="Connecting via HTTP MCP">
      <div style={{ padding: "8px 12px", fontSize: 13, lineHeight: "19px", color: "var(--ink-muted)" }}>
        <p style={{ margin: "0 0 10px" }}>
          MCP clients can connect over Streamable HTTP using <code>Authorization: Bearer &lt;token&gt;</code>. Session
          cookies are never accepted on <code>/mcp</code>.
        </p>
        <PropertyList labelWidth={88}>
          <Prop label="Endpoint">
            <code>{mcpUrl}</code>
          </Prop>
          <Prop label="Method">POST (JSON-RPC 2.0)</Prop>
          <Prop label="Desktop">Loopback only</Prop>
        </PropertyList>
        <p className="settings-note" style={{ marginTop: 10 }}>
          Revocation takes effect immediately on the next JSON-RPC call. Use <code>hosted_ai</code> whenever returned
          excerpts can reach a cloud model.
        </p>
      </div>
    </PanelSection>
  );
}
