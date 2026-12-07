import {
  CheckOutlined,
  CloseOutlined,
  DeleteOutlined,
  KeyOutlined,
  PlusOutlined,
  ReloadOutlined,
  SendOutlined,
  StopOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Segmented, Select, Space, Table, Tag, Tooltip } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import "./ai.css";
import { profileMenuItems, questionMenuItems, snippetMenuItems, tokenMenuItems } from "./aiMenus";
import type {
  AiDestination,
  AiProfile,
  AiProfileKind,
  AiQuestion,
  McpToken,
  ProbeResult,
  ReindexResult,
  Snippet,
  SnippetStatus,
} from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

type CentreMode = "ask" | "review";

const KIND_OPTIONS: { value: AiProfileKind; label: string }[] = [
  { value: "local_ollama", label: "Local Ollama (local_ai)" },
  { value: "hermes_local", label: "Nous Hermes local (local_ai)" },
  { value: "openai_compatible", label: "OpenAI-compatible" },
  { value: "openai", label: "OpenAI (hosted_ai)" },
  { value: "anthropic", label: "Anthropic Claude (hosted_ai)" },
];

function readerUrl(code: string, label: string, version: number, page: number | null, anchorId?: number | null) {
  const qs = new URLSearchParams();
  qs.set("v", String(version));
  if (page) qs.set("page", String(page));
  if (anchorId) qs.set("anchor", String(anchorId));
  return `/c/${code}/read/${encodeURIComponent(label)}?${qs.toString()}`;
}

export function AiPage() {
  const { code = "" } = useParams();
  return <AiWorkspace key={code} code={code} />;
}

function AiWorkspace({ code }: { code: string }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const snippetMenu = useContextMenuAt();
  const copy = (text: string, what: string) => sharedCopy(message, text, what);
  const [params, setParams] = useSearchParams();
  const mode: CentreMode = params.get("tab") === "review" ? "review" : "ask";
  const initialSnippetId = Number(params.get("snippet")) || null;

  const [selectedProfileId, setSelectedProfileId] = useState<number | null>(null);
  const [selectedQuestionId, setSelectedQuestionId] = useState<number | null>(null);
  const [selectedSnippetId, setSelectedSnippetId] = useState<number | null>(initialSnippetId);
  const [statusFilter, setStatusFilter] = useState<SnippetStatus | "all">("all");
  const [revealCount, setRevealCount] = useState(0);

  // Ask form
  const [questionText, setQuestionText] = useState("");
  const [probeBanner, setProbeBanner] = useState<ProbeResult | null>(null);
  const [reindexBanner, setReindexBanner] = useState<ReindexResult | null>(null);

  // New profile inline form
  const [showNewProfile, setShowNewProfile] = useState(false);
  const [profName, setProfName] = useState("");
  const [profKind, setProfKind] = useState<AiProfileKind>("local_ollama");
  const [profBaseUrl, setProfBaseUrl] = useState("http://localhost:11434");
  const [profModelId, setProfModelId] = useState("llama3.1:8b");
  const [profApiKeyEnv, setProfApiKeyEnv] = useState("");

  // New MCP token inline form
  const [showNewToken, setShowNewToken] = useState(false);
  const [tokName, setTokName] = useState("");
  const [tokDest, setTokDest] = useState<AiDestination>("hosted_ai");
  const [tokScoped, setTokScoped] = useState(true);
  const [mintedToken, setMintedToken] = useState<string | null>(null);

  // Right-panel snippet editor state (explanation & tags ONLY — verbatim_text is immutable)
  const [editExplanation, setEditExplanation] = useState("");
  const [editTags, setEditTags] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [reviewError, setReviewError] = useState<string | null>(null);

  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<AiProfile[]>("ai/profiles"),
  });

  const questions = useQuery({
    queryKey: ["ai-questions", code],
    queryFn: () => api<AiQuestion[]>(`proceedings/${code}/ai/questions`),
  });

  const snippets = useQuery({
    queryKey: ["ai-snippets", code, statusFilter],
    queryFn: () =>
      api<Snippet[]>(
        `proceedings/${code}/snippets${statusFilter !== "all" ? `?status=${statusFilter}` : ""}`,
      ),
  });

  const tokens = useQuery({
    queryKey: ["mcp-tokens"],
    queryFn: () => api<McpToken[]>("ai/mcp-tokens"),
  });

  const activeProfile =
    profiles.data?.find((p) => p.id === selectedProfileId) ??
    profiles.data?.find((p) => p.is_default && p.enabled) ??
    profiles.data?.[0] ??
    null;

  const activeQuestion =
    questions.data?.find((q) => q.id === selectedQuestionId) ?? questions.data?.[0] ?? null;

  const activeSnippet = snippets.data?.find((s) => s.id === selectedSnippetId) ?? null;

  useEffect(() => {
    if (activeSnippet) {
      setEditExplanation(activeSnippet.explanation);
      setEditTags((activeSnippet.topic_tags ?? []).join(", "));
      setReviewNote("");
      setReviewError(null);
    }
  }, [activeSnippet?.id, activeSnippet?.revision]);

  const setMode = (next: CentreMode) => {
    const p = new URLSearchParams(params);
    if (next === "review") p.set("tab", "review");
    else p.delete("tab");
    setParams(p, { replace: true });
  };

  // ---- Mutations ----

  const createProfileMut = useMutation({
    mutationFn: () =>
      api<AiProfile>("ai/profiles", {
        method: "POST",
        body: JSON.stringify({
          name: profName.trim(),
          kind: profKind,
          base_url: profBaseUrl.trim(),
          model_id: profModelId.trim(),
          api_key_env: profApiKeyEnv.trim(),
          enabled: true,
        }),
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ["ai-profiles"] });
      setSelectedProfileId(created.id);
      setShowNewProfile(false);
      setProfName("");
    },
  });

  const deleteProfileMut = useMutation({
    mutationFn: (id: number) => api(`ai/profiles/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-profiles"] }),
  });

  const probeProfileMut = useMutation({
    mutationFn: (id: number) => api<ProbeResult>(`ai/profiles/${id}/probe`, { method: "POST" }),
    onSuccess: (res) => setProbeBanner(res),
  });

  const askMut = useMutation({
    mutationFn: () =>
      api<AiQuestion>(`proceedings/${code}/ai/questions`, {
        method: "POST",
        body: JSON.stringify({
          question: questionText.trim(),
          profile_id: activeProfile?.id ?? null,
        }),
      }),
    onSuccess: (q) => {
      qc.invalidateQueries({ queryKey: ["ai-questions", code] });
      setSelectedQuestionId(q.id);
      setQuestionText("");
    },
  });

  const reindexMut = useMutation({
    mutationFn: () =>
      api<ReindexResult>(`proceedings/${code}/ai/reindex-embeddings`, {
        method: "POST",
        body: JSON.stringify({ profile_id: activeProfile?.id ?? null }),
      }),
    onSuccess: (res) => setReindexBanner(res),
  });

  const reviewSnippetMut = useMutation({
    mutationFn: (vars: { status?: SnippetStatus }) => {
      if (!activeSnippet) throw new Error("No snippet selected");
      const tags = editTags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      return api<Snippet>(`proceedings/${code}/snippets/${activeSnippet.id}/review`, {
        method: "POST",
        body: JSON.stringify({
          status: vars.status,
          explanation: editExplanation,
          topic_tags: tags,
          note: reviewNote,
          expected_revision: activeSnippet.revision,
        }),
      });
    },
    onSuccess: () => {
      setReviewError(null);
      setReviewNote("");
      qc.invalidateQueries({ queryKey: ["ai-snippets", code] });
    },
    onError: (err) => {
      if (err instanceof ApiError) setReviewError(`${err.status}: ${err.message}`);
      else setReviewError(String(err));
    },
  });

  const createTokenMut = useMutation({
    mutationFn: () =>
      api<McpToken>("ai/mcp-tokens", {
        method: "POST",
        body: JSON.stringify({
          name: tokName.trim(),
          destination: tokDest,
          proceeding_code: tokScoped ? code : null,
        }),
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ["mcp-tokens"] });
      setMintedToken(created.token ?? null);
      setShowNewToken(false);
      setTokName("");
    },
  });

  const revokeTokenMut = useMutation({
    mutationFn: (id: number) => api<McpToken>(`ai/mcp-tokens/${id}/revoke`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["mcp-tokens"] }),
  });

  // ---- Snippet Review Table Columns ----

  const candidateCount = (snippets.data ?? []).filter((s) => s.status === "candidate").length;

  const snippetColumns: ColumnsType<Snippet> = [
    {
      title: "Status",
      dataIndex: "status",
      width: 96,
      render: (status: SnippetStatus) => (
        <span className={`ai-badge ai-badge-${status}`}>{status}</span>
      ),
    },
    {
      title: "Kind",
      dataIndex: "kind",
      width: 92,
      render: (kind: string) => <span className="ai-mono">{kind}</span>,
    },
    {
      title: "Explanation / Quote",
      key: "summary",
      ellipsis: true,
      render: (_, s) => (
        <div>
          <div style={{ fontWeight: 500 }}>
            {s.explanation || <span className="muted">No explanation yet</span>}
          </div>
          <div className="muted" style={{ fontSize: 12 }}>
            “{s.verbatim_text.slice(0, 120)}
            {s.verbatim_text.length > 120 ? "…" : ""}”
          </div>
        </div>
      ),
    },
    {
      title: "Source",
      key: "source",
      width: 120,
      render: (_, s) => {
        const a = s.anchors[0];
        return a ? (
          <RefLink to={readerUrl(code, a.label, a.version, a.page_start, a.anchor_id)} title="Open this passage in the reader">
            <span className="ai-mono">
              {a.label} p.{a.page_start ?? 1}
            </span>
          </RefLink>
        ) : (
          <span className="muted">—</span>
        );
      },
    },
    {
      title: "Rev",
      dataIndex: "revision",
      width: 48,
      render: (rev: number) => <span className="ai-mono">r{rev}</span>,
    },
  ];

  // ---- Left Panel ----

  const leftContent = (
    <>
      <PanelSection
        title="AI profiles"
        count={profiles.data?.length ?? 0}
        extra={
          <Button
            type="text"
            size="small"
            icon={<PlusOutlined />}
            aria-label="New AI profile"
            onClick={() => setShowNewProfile((v) => !v)}
          />
        }
      >
        {(profiles.data ?? []).map((p) => (
          <ContextMenu
            key={p.id}
            label={`Actions for profile ${p.name}`}
            items={() =>
              profileMenuItems(p, {
                select: () => setSelectedProfileId(p.id),
                probe: () => {
                  setSelectedProfileId(p.id);
                  probeProfileMut.mutate(p.id);
                },
                remove: () => deleteProfileMut.mutate(p.id),
                copy,
                busy: deleteProfileMut.isPending,
              })
            }
          >
            <ListRow
              selected={activeProfile?.id === p.id}
              title={p.name}
              meta={p.model_id}
              trailing={
                <span className={`ai-badge ${p.destination === "local_ai" ? "ai-badge-local" : "ai-badge-hosted"}`}>
                  {p.destination === "local_ai" ? "local" : "hosted"}
                </span>
              }
              onClick={() => setSelectedProfileId(p.id)}
            />
          </ContextMenu>
        ))}
        {activeProfile && (
          <div className="ai-form-row" style={{ marginTop: 6 }}>
            <Button
              size="small"
              icon={<ThunderboltOutlined />}
              loading={probeProfileMut.isPending}
              onClick={() => probeProfileMut.mutate(activeProfile.id)}
            >
              Probe
            </Button>
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              loading={deleteProfileMut.isPending}
              onClick={() => deleteProfileMut.mutate(activeProfile.id)}
            >
              Delete
            </Button>
          </div>
        )}
        {probeBanner && (
          <Alert
            style={{ marginTop: 6 }}
            type={probeBanner.ok ? "success" : "warning"}
            showIcon
            closable
            onClose={() => setProbeBanner(null)}
            message={probeBanner.ok ? "Reachable" : "Probe failed"}
            description={probeBanner.detail}
          />
        )}
        {showNewProfile && (
          <div className="ai-form">
            <Input
              size="small"
              placeholder="Profile name (e.g. Local Ollama)"
              value={profName}
              onChange={(e) => setProfName(e.target.value)}
            />
            <Select
              size="small"
              value={profKind}
              options={KIND_OPTIONS}
              onChange={(v) => {
                setProfKind(v);
                if (v === "local_ollama") {
                  setProfBaseUrl("http://localhost:11434");
                  setProfModelId("llama3.1:8b");
                  setProfApiKeyEnv("");
                } else if (v === "hermes_local") {
                  setProfBaseUrl("http://localhost:8080");
                  setProfModelId("NousResearch/Hermes-3-Llama-3.1-8B");
                  setProfApiKeyEnv("");
                } else if (v === "openai") {
                  setProfBaseUrl("");
                  setProfModelId("gpt-4.1-mini");
                  setProfApiKeyEnv("OPENAI_API_KEY");
                } else if (v === "anthropic") {
                  setProfBaseUrl("");
                  setProfModelId("claude-sonnet-4-5");
                  setProfApiKeyEnv("ANTHROPIC_API_KEY");
                }
              }}
            />
            {(profKind === "local_ollama" || profKind === "hermes_local" || profKind === "openai_compatible") && (
              <Input
                size="small"
                placeholder="Base URL (e.g. http://localhost:11434)"
                value={profBaseUrl}
                onChange={(e) => setProfBaseUrl(e.target.value)}
              />
            )}
            <Input
              size="small"
              placeholder="Model ID"
              value={profModelId}
              onChange={(e) => setProfModelId(e.target.value)}
            />
            {(profKind === "openai" || profKind === "anthropic" || profKind === "openai_compatible") && (
              <Input
                size="small"
                placeholder="API key env var (e.g. OPENAI_API_KEY)"
                value={profApiKeyEnv}
                onChange={(e) => setProfApiKeyEnv(e.target.value)}
              />
            )}
            <div className="ai-form-row">
              <Button
                type="primary"
                size="small"
                disabled={!profName.trim() || !profModelId.trim()}
                loading={createProfileMut.isPending}
                onClick={() => createProfileMut.mutate()}
              >
                Save profile
              </Button>
              <Button size="small" onClick={() => setShowNewProfile(false)}>
                Cancel
              </Button>
            </div>
          </div>
        )}
      </PanelSection>

      <PanelSection title="Recent questions" count={questions.data?.length ?? 0}>
        {(questions.data ?? []).map((q) => {
          const openQ = () => {
            setSelectedQuestionId(q.id);
            setMode("ask");
          };
          return (
          <ContextMenu key={q.id} label={`Actions for question ${q.id}`} items={() => questionMenuItems(q, { open: openQ, copy })}>
            <ListRow
              selected={activeQuestion?.id === q.id && mode === "ask"}
              title={q.question}
              secondary={`${q.profile_name ?? "No profile"} · ${q.status}`}
              onClick={openQ}
            />
          </ContextMenu>
          );
        })}
        {(questions.data?.length ?? 0) === 0 && <div className="muted">No questions asked yet.</div>}
      </PanelSection>

      <PanelSection
        title="MCP tokens"
        count={tokens.data?.length ?? 0}
        defaultOpen={false}
        extra={
          <Button
            type="text"
            size="small"
            icon={<KeyOutlined />}
            aria-label="New MCP token"
            onClick={() => setShowNewToken((v) => !v)}
          />
        }
      >
        {mintedToken && (
          <div className="ai-token-box">
            <div>Copy now (shown once):</div>
            <div>{mintedToken}</div>
          </div>
        )}
        {showNewToken && (
          <div className="ai-form">
            <Input
              size="small"
              placeholder="Token name (e.g. claude-code)"
              value={tokName}
              onChange={(e) => setTokName(e.target.value)}
            />
            <Select
              size="small"
              value={tokDest}
              onChange={setTokDest}
              options={[
                { value: "hosted_ai", label: "hosted_ai (Codex / Claude Code)" },
                { value: "local_ai", label: "local_ai (Local Hermes only)" },
              ]}
            />
            <Select
              size="small"
              value={tokScoped ? "this" : "all"}
              onChange={(v) => setTokScoped(v === "this")}
              options={[
                { value: "this", label: `Pinned to ${code}` },
                { value: "all", label: "All proceedings" },
              ]}
            />
            <div className="ai-form-row">
              <Button
                type="primary"
                size="small"
                disabled={!tokName.trim()}
                loading={createTokenMut.isPending}
                onClick={() => createTokenMut.mutate()}
              >
                Mint token
              </Button>
              <Button size="small" onClick={() => setShowNewToken(false)}>
                Cancel
              </Button>
            </div>
          </div>
        )}
        {(tokens.data ?? []).map((t) => (
          <ContextMenu
            key={t.id}
            label={`Actions for token ${t.name}`}
            items={() => tokenMenuItems(t, { revoke: () => revokeTokenMut.mutate(t.id), copy })}
          >
            <ListRow
              title={t.name}
              secondary={`${t.destination} · ${t.proceeding ?? "all"} · ${t.active ? "active" : "revoked"}`}
              trailing={
                t.active ? (
                  <Tooltip title="Revoke token">
                    <StopOutlined
                      onClick={(e) => {
                        e.stopPropagation();
                        revokeTokenMut.mutate(t.id);
                      }}
                    />
                  </Tooltip>
                ) : undefined
              }
            />
          </ContextMenu>
        ))}
      </PanelSection>
    </>
  );

  // ---- Right Panel (Selected Snippet Details) ----

  const rightContent = activeSnippet ? (
    <>
      <PanelSection title="Verbatim quote (cannot be edited)">
        <div className="ai-verbatim">{activeSnippet.verbatim_text}</div>
        <div className="ai-mono">SHA-256: {activeSnippet.quote_sha256.slice(0, 16)}…</div>
        <div style={{ marginTop: 6, display: "flex", flexWrap: "wrap", gap: 6 }}>
          {activeSnippet.anchors.map((a) => (
            <Link
              key={a.anchor_id}
              className="ai-cite-link"
              to={readerUrl(code, a.label, a.version, a.page_start, a.anchor_id)}
            >
              {a.label} v{a.version} p.{a.page_start ?? 1}
            </Link>
          ))}
        </div>
      </PanelSection>

      <PanelSection title="Details">
        <PropertyList labelWidth={92}>
          <Prop label="Status">
            <span className={`ai-badge ai-badge-${activeSnippet.status}`}>{activeSnippet.status}</span>
          </Prop>
          <Prop label="Kind">{activeSnippet.kind}</Prop>
          <Prop label="Revision">r{activeSnippet.revision}</Prop>
          <Prop label="Claim">
            {activeSnippet.claim_local_id ? (
              <RefLink to={claimUrl(code, activeSnippet.claim_local_id)} title="Open the claim">
                {activeSnippet.claim_local_id}
              </RefLink>
            ) : null}
          </Prop>
          <Prop label="Provider">
            {activeSnippet.provider_name
              ? `${activeSnippet.provider_name} (${activeSnippet.model_id})`
              : null}
          </Prop>
          <Prop label="Reviewed by">{activeSnippet.reviewed_by}</Prop>
        </PropertyList>
      </PanelSection>

      <PanelSection title="Review and annotation">
        {reviewError && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 8 }}
            message="Review failed"
            description={reviewError}
          />
        )}
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div>
            <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
              Explanation / Summary (editable; never alters verbatim quote)
            </div>
            <Input.TextArea
              rows={3}
              value={editExplanation}
              onChange={(e) => setEditExplanation(e.target.value)}
            />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
              Topic tags (comma-separated)
            </div>
            <Input size="small" value={editTags} onChange={(e) => setEditTags(e.target.value)} />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 11, marginBottom: 2 }}>
              Review note
            </div>
            <Input
              size="small"
              placeholder="Optional audit note"
              value={reviewNote}
              onChange={(e) => setReviewNote(e.target.value)}
            />
          </div>
          <Space wrap size={6}>
            <Button
              type="primary"
              size="small"
              icon={<CheckOutlined />}
              loading={reviewSnippetMut.isPending}
              onClick={() => reviewSnippetMut.mutate({ status: "approved" })}
            >
              Approve
            </Button>
            <Button
              danger
              size="small"
              icon={<CloseOutlined />}
              loading={reviewSnippetMut.isPending}
              onClick={() => reviewSnippetMut.mutate({ status: "rejected" })}
            >
              Reject
            </Button>
            <Button
              size="small"
              loading={reviewSnippetMut.isPending}
              onClick={() => reviewSnippetMut.mutate({})}
            >
              Save edits
            </Button>
          </Space>
        </div>
      </PanelSection>

      <PanelSection title="Review history" count={activeSnippet.reviews?.length ?? 0}>
        {(activeSnippet.reviews ?? []).map((r) => (
          <div key={r.id} className="ai-review-item">
            <div>
              <strong>{r.reviewer}</strong>: {r.previous_status} → <strong>{r.new_status}</strong>
            </div>
            {r.note && <div className="muted">{r.note}</div>}
          </div>
        ))}
        {(activeSnippet.reviews?.length ?? 0) === 0 && (
          <div className="muted">No reviews recorded yet.</div>
        )}
      </PanelSection>
    </>
  ) : (
    <div className="muted" style={{ padding: 12 }}>
      Select a snippet in AI Review to inspect its immutable verbatim quote, edit annotations, or approve/reject.
    </div>
  );

  // ---- Centre Area ----

  return (
    <Workspace
      id="ai"
      left={{ title: "AI & MCP", content: leftContent }}
      right={{ title: activeSnippet ? `Snippet #${activeSnippet.id}` : "Snippet details", content: rightContent }}
      reveal={{ right: revealCount }}
    >
      <div className="ai-centre">
        <Toolbar>
          <Segmented
            size="small"
            value={mode}
            onChange={(v) => setMode(v as CentreMode)}
            options={[
              { value: "ask", label: "Ask" },
              {
                value: "review",
                label: candidateCount > 0 ? `AI Review (${candidateCount})` : "AI Review",
              },
            ]}
          />
          <div style={{ flex: 1 }} />
          {activeProfile && (
            <span
              className={`ai-badge ${
                activeProfile.destination === "local_ai" ? "ai-badge-local" : "ai-badge-hosted"
              }`}
            >
              {activeProfile.name} · {activeProfile.destination}
            </span>
          )}
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={reindexMut.isPending}
            onClick={() => reindexMut.mutate()}
          >
            Reindex embeddings
          </Button>
        </Toolbar>

        <div className="ai-scroll">
          {reindexBanner && (
            <Alert
              type="info"
              showIcon
              closable
              style={{ marginBottom: 10 }}
              onClose={() => setReindexBanner(null)}
              message={`Indexed ${reindexBanner.blocks_indexed} passage(s) and ${reindexBanner.snippets_indexed} approved snippet(s) (${reindexBanner.model_id}).`}
            />
          )}

          {mode === "ask" ? (
            <div>
              {activeProfile?.destination === "hosted_ai" && (
                <Alert
                  type="warning"
                  showIcon
                  style={{ marginBottom: 10 }}
                  message="Hosted AI profile active — privileged and restricted items are excluded before sending context."
                />
              )}

              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <Input.TextArea
                  rows={3}
                  placeholder={`Ask a scoped question about proceeding ${code}…`}
                  value={questionText}
                  onChange={(e) => setQuestionText(e.target.value)}
                  onPressEnter={(e) => {
                    if ((e.metaKey || e.ctrlKey) && questionText.trim()) {
                      e.preventDefault();
                      askMut.mutate();
                    }
                  }}
                />
                <div className="ai-form-row">
                  <Button
                    type="primary"
                    size="small"
                    icon={<SendOutlined />}
                    disabled={!questionText.trim()}
                    loading={askMut.isPending}
                    onClick={() => askMut.mutate()}
                  >
                    Ask
                  </Button>
                  <span className="muted" style={{ fontSize: 12 }}>
                    ⌘/Ctrl+Enter to submit
                  </span>
                </div>
              </div>

              {activeQuestion && (
                <div className="ai-answer">
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <strong>{activeQuestion.question}</strong>
                    {activeQuestion.destination && (
                      <Tag>{activeQuestion.destination}</Tag>
                    )}
                  </div>

                  {activeQuestion.status === "auth_error" && (
                    <Alert
                      style={{ marginTop: 8 }}
                      type="error"
                      showIcon
                      message="Provider authentication error (ordinary search remains available)"
                      description={activeQuestion.error_detail}
                    />
                  )}
                  {activeQuestion.status === "provider_error" && (
                    <Alert
                      style={{ marginTop: 8 }}
                      type="error"
                      showIcon
                      message="Provider unavailable (ordinary search remains available)"
                      description={activeQuestion.error_detail}
                    />
                  )}
                  {activeQuestion.status === "no_results" && (
                    <Alert
                      style={{ marginTop: 8 }}
                      type="info"
                      showIcon
                      message="No matching passages found"
                      description={activeQuestion.error_detail}
                    />
                  )}

                  {activeQuestion.answer && (
                    <div className="ai-answer-text">{activeQuestion.answer}</div>
                  )}

                  {activeQuestion.citations.length > 0 && (
                    <div className="ai-cite-list">
                      <div className="ps-title">Citations ({activeQuestion.citations.length})</div>
                      {activeQuestion.citations.map((c, idx) => (
                        <div key={`${c.label}-${c.version}-${c.page}-${idx}`} className="ai-cite-item">
                          <Link
                            className="ai-cite-link"
                            to={readerUrl(code, c.label, c.version, c.page, c.anchor_id)}
                          >
                            {c.label} v{c.version} p.{c.page}
                            {c.anchor_id ? ` (anchor #${c.anchor_id})` : ""}
                          </Link>
                          {c.quote && <span className="muted">“{c.quote}”</span>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div>
              <div className="ai-form-row" style={{ marginBottom: 8 }}>
                <Segmented
                  size="small"
                  value={statusFilter}
                  onChange={(v) => setStatusFilter(v as SnippetStatus | "all")}
                  options={[
                    { value: "all", label: "All" },
                    { value: "candidate", label: "Candidate" },
                    { value: "approved", label: "Approved" },
                    { value: "rejected", label: "Rejected" },
                    { value: "stale", label: "Stale" },
                  ]}
                />
              </div>
              <Table<Snippet>
                size="small"
                rowKey="id"
                loading={snippets.isPending}
                dataSource={snippets.data ?? []}
                columns={snippetColumns}
                pagination={{ pageSize: 25, hideOnSinglePage: true }}
                rowClassName={(s) => (s.id === activeSnippet?.id ? "ai-snippet-row-selected" : "")}
                onRow={(s) => {
                  const open = () => {
                    setSelectedSnippetId(s.id);
                    setRevealCount((c) => c + 1);
                  };
                  const a = s.anchors[0];
                  return {
                    onClick: open,
                    style: { cursor: "pointer" },
                    ...snippetMenu.bind(() =>
                      snippetMenuItems(s, {
                        open,
                        isOpen: s.id === activeSnippet?.id,
                        sourceUrl: a ? readerUrl(code, a.label, a.version, a.page_start, a.anchor_id) : null,
                        go: navigate,
                        snippetUrl: `/c/${code}/ai?tab=review&snippet=${s.id}`,
                        approve: () => reviewSnippetMut.mutate({ status: "approved" }),
                        reject: () => reviewSnippetMut.mutate({ status: "rejected" }),
                        busy: reviewSnippetMut.isPending,
                        copy,
                      }),
                    ),
                  };
                }}
              />
              {snippetMenu.menu}
            </div>
          )}
        </div>
      </div>
    </Workspace>
  );
}
