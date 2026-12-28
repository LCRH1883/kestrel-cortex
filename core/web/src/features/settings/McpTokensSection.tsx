import { CopyOutlined, KeyOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select, Skeleton } from "antd";
import { useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import type { AiDestination, McpToken } from "../ai/types";
import { AgentConnectPanel } from "./AgentConnectPanel";
import { SectionHead } from "./SettingsParts";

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
  const [connectId, setConnectId] = useState<number | null>(null);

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
      // Only a hosted token fits these agents: a local one would let marked items leave this computer.
      setConnectId(created.destination === "hosted_ai" ? created.id : null);
      setShowMint(false);
      setName("");
      message.success(`Created the token "${created.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not create the token.");
    },
  });

  const revokeMut = useMutation({
    mutationFn: (id: number) => api<McpToken>(`ai/mcp-tokens/${id}/revoke`, { method: "POST" }),
    onSuccess: (revoked) => {
      queryClient.invalidateQueries({ queryKey: ["mcp-tokens"] });
      message.success(`Revoked the token "${revoked.name}".`);
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not revoke MCP token.");
    },
  });

  const tokens = data ?? [];
  const connecting = tokens.find((t) => t.id === connectId && t.active && t.destination === "hosted_ai");

  return (
    <>
      <SectionHead
        title="MCP tokens"
        lead="A token lets an AI program outside this app read your cases. You can take it back at any time."
        how={<McpTokensHow />}
        action={
          <Button type="primary" icon={<KeyOutlined />} disabled={showMint} onClick={() => setShowMint(true)}>
            Create a token
          </Button>
        }
      />
      {!showMint && (
        <p className="settings-note set-gap">
          Using Claude Code, Codex or Gemini already?{" "}
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setDestination("hosted_ai");
              setShowMint(true);
            }}
          >
            Add these cases to it
          </button>
        </p>
      )}

      {error && (
        <Alert
          type="warning"
          showIcon
          title="Could not load MCP tokens"
          description={error.message}
        />
      )}

      {mintedToken && (
        <Alert
          type="success"
          showIcon
          closable
          onClose={() => setMintedToken(null)}
          title="Copy this token now. It is shown once."
          description={
            <div className="set-inline">
              <code>{mintedToken}</code>
              <Button size="small" icon={<CopyOutlined />} onClick={() => copy(mintedToken, "MCP token")}>
                Copy
              </Button>
            </div>
          }
        />
      )}

      {connecting && <AgentConnectPanel key={connecting.id} token={connecting} onClose={() => setConnectId(null)} />}

      {showMint && (
        <div className="settings-backup-controls set-inset">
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
            <label className="settings-field-label" htmlFor="mcp-tok-dest">Who reads what it returns</label>
            <Select
              id="mcp-tok-dest"
              value={destination}
              onChange={setDestination}
              options={[
                { value: "hosted_ai", label: "An online model (Claude Code, Codex, any cloud model)" },
                { value: "local_ai", label: "A model on this computer only" },
              ]}
            />
          </div>
          <div>
            <label className="settings-field-label" htmlFor="mcp-tok-proc">Case</label>
            <Select
              id="mcp-tok-proc"
              value={proceedingCode}
              onChange={setProceedingCode}
              options={[
                { value: "", label: "All cases (the program says which)" },
                ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} — ${p.title}` })),
              ]}
            />
          </div>
          <div className="settings-actions">
            <Button
              type="primary"
              disabled={!name.trim()}
              loading={mintMut.isPending}
              onClick={() => mintMut.mutate()}
            >
              Create token
            </Button>
            <Button onClick={() => setShowMint(false)}>Cancel</Button>
          </div>
        </div>
      )}

      {isPending ? (
        <Skeleton active paragraph={{ rows: 3 }} />
      ) : error ? null : tokens.length === 0 ? (
        <p className="settings-proc-meta set-gap">No tokens yet.</p>
      ) : (
        <table className="set-table set-gap" aria-label="MCP access tokens">
          <thead>
            <tr>
              <th>Name</th>
              <th>May read</th>
              <th>Made</th>
              <th>Last used</th>
              <th>State</th>
              <th className="set-table-more"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {tokens.map((t) => (
              <tr key={t.id}>
                <td>
                  <strong>{t.name}</strong>
                  <span className="settings-note">{t.destination === "hosted_ai" ? "Online model" : "On this computer only"}</span>
                </td>
                <td>{t.proceeding ? `Case ${t.proceeding}` : "All cases"}</td>
                <td className="num">{formatDateTime(t.created_at)}</td>
                <td className="num">{t.last_used_at ? formatDateTime(t.last_used_at) : "Never"}</td>
                <td><StatusChip tone={t.active ? "ok" : "neutral"}>{t.active ? "Active" : "Revoked"}</StatusChip></td>
                <td className="set-table-more">
                  {t.active && (
                    <MoreMenu
                      label={`More actions for ${t.name}`}
                      items={[
                        ...(t.destination === "hosted_ai"
                          ? [{ key: "connect", label: "Add to my agent", onSelect: () => setConnectId(t.id) }]
                          : []),
                        {
                          key: "revoke",
                          label: "Revoke",
                          danger: true,
                          disabled: revokeMut.isPending,
                          reason: "Busy",
                          onSelect: () => revokeMut.mutate(t.id),
                        },
                      ]}
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function McpTokensHow() {
  const mcpUrl = `${window.location.origin}/mcp`;
  return (
    <>
        <p>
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
        <p>
          Revocation takes effect immediately on the next JSON-RPC call. Use <code>hosted_ai</code> whenever returned
          excerpts can reach a cloud model.
        </p>
      </>
  );
}
