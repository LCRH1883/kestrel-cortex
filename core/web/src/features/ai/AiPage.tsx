import {
  CheckOutlined,
  CloseOutlined,
  ReloadOutlined,
  SendOutlined,
  SettingOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Dropdown, Input, Segmented, Space, Spin, Table, Tag } from "antd";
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
import { AgentRunsPanel } from "./AgentRunsPanel";
import { AiModelSelector } from "./AiModelSelector";
import { ProposalsPanel } from "./ProposalsPanel";
import { questionMenuItems, snippetMenuItems } from "./aiMenus";
import type {
  AgentRegistryEntry,
  AiProfile,
  AiQuestion,
  ProposalListResponse,
  ReasoningEffort,
  ReindexResult,
  Snippet,
  SnippetStatus,
} from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

type CentreMode = "ask" | "runs" | "proposals" | "review";

function isInFlight(status: AiQuestion["status"] | undefined): boolean {
  return status === "queued" || status === "running";
}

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
  const tabParam = params.get("tab");
  const mode: CentreMode =
    tabParam === "review"
      ? "review"
      : tabParam === "runs"
        ? "runs"
        : tabParam === "proposals"
          ? "proposals"
          : "ask";
  const proposalRunFilter = params.get("run");
  const initialRunPrompt = params.get("prompt");
  const initialSnippetId = Number(params.get("snippet")) || null;

  const [selectedProfileId, setSelectedProfileId] = useState<number | null>(null);
  const [askModelId, setAskModelId] = useState("");
  const [askReasoningEffort, setAskReasoningEffort] = useState<ReasoningEffort>("");
  const [askFastMode, setAskFastMode] = useState(false);
  const [selectedQuestionId, setSelectedQuestionId] = useState<number | null>(null);
  const [selectedSnippetId, setSelectedSnippetId] = useState<number | null>(initialSnippetId);
  const [statusFilter, setStatusFilter] = useState<SnippetStatus | "all">("all");
  const [revealCount, setRevealCount] = useState(0);
  const [handoffPrompt, setHandoffPrompt] = useState<string | null>(null);

  // Ask form
  const [questionText, setQuestionText] = useState("");

  // Right-panel snippet editor state (explanation & tags ONLY — verbatim_text is immutable)
  const [editExplanation, setEditExplanation] = useState("");
  const [editTags, setEditTags] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [reviewError, setReviewError] = useState<string | null>(null);

  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<(AiProfile & { can_reindex: boolean })[]>("ai/profiles"),
  });

  const agentRegistry = useQuery({
    queryKey: ["ai-agent-registry"],
    queryFn: () => api<{ agents: AgentRegistryEntry[] }>("ai/agents/registry"),
  });

  const installedAgents = (agentRegistry.data?.agents ?? []).filter((a) => a.available);
  const readyAgents = installedAgents.filter((a) =>
    Boolean(a.auth?.signed_in || a.has_api_key || a.api_key_present),
  );
  const primaryReadyAgent = readyAgents[0] ?? null;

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

  const pendingProposals = useQuery({
    queryKey: ["ai-proposals-pending", code],
    queryFn: () => api<ProposalListResponse>(`proceedings/${code}/ai/proposals?status=pending`),
  });

  const enabledProfiles = (profiles.data ?? []).filter((p) => p.enabled);

  const activeProfile =
    enabledProfiles.find((p) => p.id === selectedProfileId) ??
    enabledProfiles.find((p) => p.is_default) ??
    enabledProfiles[0] ??
    null;

  const listedQuestion =
    questions.data?.find((q) => q.id === selectedQuestionId) ?? questions.data?.[0] ?? null;

  const shouldPoll = isInFlight(listedQuestion?.status);

  const polledQuestion = useQuery({
    queryKey: ["ai-question", code, listedQuestion?.id],
    queryFn: () => api<AiQuestion>(`proceedings/${code}/ai/questions/${listedQuestion!.id}`),
    enabled: Boolean(listedQuestion?.id && shouldPoll),
    refetchInterval: (query) => (isInFlight(query.state.data?.status) ? 1500 : false),
  });

  const activeQuestion =
    polledQuestion.data && polledQuestion.data.id === listedQuestion?.id
      ? polledQuestion.data
      : listedQuestion;

  useEffect(() => {
    const polled = polledQuestion.data;
    if (
      polled &&
      listedQuestion &&
      polled.id === listedQuestion.id &&
      !isInFlight(polled.status) &&
      listedQuestion.status !== polled.status
    ) {
      qc.invalidateQueries({ queryKey: ["ai-questions", code] });
    }
  }, [polledQuestion.data, listedQuestion, qc, code]);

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
    if (next === "review" || next === "runs" || next === "proposals") p.set("tab", next);
    else p.delete("tab");
    if (next !== "proposals") p.delete("run");
    setParams(p, { replace: true });
  };

  const openProposalsForRun = (runId: string) => {
    const p = new URLSearchParams(params);
    p.set("tab", "proposals");
    p.set("run", runId);
    setParams(p, { replace: true });
  };

  const clearProposalRunFilter = () => {
    const p = new URLSearchParams(params);
    p.delete("run");
    setParams(p, { replace: true });
  };

  const clearRunPromptParam = () => {
    if (params.has("prompt")) {
      const p = new URLSearchParams(params);
      p.delete("prompt");
      setParams(p, { replace: true });
    }
    setHandoffPrompt(null);
  };

  const sendToAgentRuns = (text?: string) => {
    const clean = (text ?? questionText).trim();
    if (clean) {
      setHandoffPrompt(clean);
      setQuestionText("");
    }
    setMode("runs");
  };

  // ---- Mutations ----

  const askMut = useMutation({
    mutationFn: () =>
      api<AiQuestion>(`proceedings/${code}/ai/questions`, {
        method: "POST",
        body: JSON.stringify({
          question: questionText.trim(),
          profile_id: activeProfile?.id ?? null,
          model_id: askModelId.trim(),
          reasoning_effort: askReasoningEffort,
          fast_mode: askFastMode,
        }),
      }),
    onSuccess: (q) => {
      qc.setQueryData(["ai-question", code, q.id], q);
      qc.setQueryData<AiQuestion[]>(["ai-questions", code], (old) => [
        q,
        ...(old ?? []).filter((item) => item.id !== q.id),
      ]);
      qc.invalidateQueries({ queryKey: ["ai-questions", code] });
      setSelectedQuestionId(q.id);
      setQuestionText("");
    },
  });

  const reindexMut = useMutation({
    mutationFn: (profileId: number | null) =>
      api<ReindexResult & { fallback_count: number }>(`proceedings/${code}/ai/reindex-embeddings`, {
        method: "POST",
        body: JSON.stringify({ profile_id: profileId }),
      }),
  });
  const reindexBanner = reindexMut.data;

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

  // ---- Snippet Review Table Columns ----

  const candidateCount = (snippets.data ?? []).filter((s) => s.status === "candidate").length;
  const pendingProposalCount = pendingProposals.data?.pending_count ?? 0;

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
        title="Managed agents"
        count={readyAgents.length}
        extra={
          <Link to="/settings?section=ai-agents" style={{ fontSize: 12 }}>
            Manage
          </Link>
        }
      >
        {installedAgents.map((a) => {
          const signedIn = Boolean(a.auth?.signed_in || a.has_api_key || a.api_key_present);
          return (
            <ListRow
              key={a.id}
              selected={mode === "runs" && primaryReadyAgent?.id === a.id}
              title={a.display_name}
              meta={a.installed_version ? `v${a.installed_version}` : a.provider_name}
              trailing={
                <span className={`ai-badge ${signedIn ? "ai-badge-local" : "ai-badge-candidate"}`}>
                  {signedIn ? "signed in" : "sign in"}
                </span>
              }
              onClick={() => setMode("runs")}
            />
          );
        })}
        {!agentRegistry.isPending && installedAgents.length === 0 && (
          <div className="muted" style={{ fontSize: 12 }}>
            No managed CLI installed.{" "}
            <Link to="/settings?section=ai-agents">Install in Settings → AI agents</Link>.
          </div>
        )}
      </PanelSection>

      <PanelSection
        title="AI provider"
        count={enabledProfiles.length}
        extra={
          <Link to="/settings?section=ai-providers" style={{ fontSize: 12 }}>
            Manage
          </Link>
        }
      >
        {enabledProfiles.map((p) => (
          <ListRow
            key={p.id}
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
        ))}
        {!profiles.isPending && enabledProfiles.length === 0 && (
          <div className="muted" style={{ fontSize: 12 }}>
            {primaryReadyAgent ? (
              <>
                Using <strong>{primaryReadyAgent.display_name}</strong> under Agent runs. Or add a direct API/local
                provider in <Link to="/settings?section=ai-providers">AI providers</Link>.
              </>
            ) : (
              <>
                No AI provider configured.{" "}
                <Link to="/settings?section=ai-providers">Configure in Settings → AI providers</Link>.
              </>
            )}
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
            <ContextMenu
              key={q.id}
              label={`Actions for question ${q.id}`}
              items={() => questionMenuItems(q, { open: openQ, copy })}
            >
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

      <PanelSection title="AI setup" defaultOpen={false}>
        <ListRow
          title={
            <span>
              <SettingOutlined style={{ marginRight: 6 }} />
              AI agents (CLI)
            </span>
          }
          onClick={() => navigate("/settings?section=ai-agents")}
        />
        <ListRow
          title={
            <span>
              <SettingOutlined style={{ marginRight: 6 }} />
              AI providers
            </span>
          }
          onClick={() => navigate("/settings?section=ai-providers")}
        />
        <ListRow
          title={
            <span>
              <SettingOutlined style={{ marginRight: 6 }} />
              MCP tokens
            </span>
          }
          onClick={() => navigate("/settings?section=mcp-tokens")}
        />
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
            aria-label="Mode"
            size="small"
            value={mode}
            onChange={(v) => setMode(v as CentreMode)}
            options={[
              { value: "ask", label: "Ask" },
              { value: "runs", label: "Agent runs" },
              {
                value: "proposals",
                label:
                  pendingProposalCount > 0
                    ? `Proposals (${pendingProposalCount})`
                    : "Proposals",
              },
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
          <Dropdown
            disabled={reindexMut.isPending}
            trigger={["click"]}
            menu={{
              items: [
                { key: "offline", label: "Offline hash" },
                ...enabledProfiles.filter((p) => p.can_reindex).map((p) => ({
                  key: String(p.id),
                  label: `Local · ${p.name} · ${p.embedding_model_id}`,
                })),
              ],
              onClick: ({ key }) => reindexMut.mutate(key === "offline" ? null : Number(key)),
            }}
          >
            <Button size="small" icon={<ReloadOutlined />} loading={reindexMut.isPending}>
              Reindex embeddings
            </Button>
          </Dropdown>
        </Toolbar>

        <div className="ai-scroll">
          {reindexMut.isError && (
            <Alert
              type="error"
              showIcon
              closable
              style={{ marginBottom: 10 }}
              onClose={() => reindexMut.reset()}
              message={`Could not reindex embeddings. ${reindexMut.error.message}`}
            />
          )}
          {reindexBanner && (
            <Alert
              type={reindexBanner.fallback_count ? "warning" : "info"}
              showIcon
              closable
              style={{ marginBottom: 10 }}
              onClose={() => reindexMut.reset()}
              message={`Indexed ${reindexBanner.blocks_indexed} passage(s) and ${reindexBanner.snippets_indexed} approved snippet(s) (${reindexBanner.model_id}).`}
              description={reindexBanner.fallback_count
                ? `The selected local model was unavailable. Used offline hashing for ${reindexBanner.fallback_count} item(s).`
                : undefined}
            />
          )}

          {mode === "runs" ? (
            <AgentRunsPanel
              code={code}
              initialPrompt={handoffPrompt ?? initialRunPrompt}
              onConsumeInitialPrompt={clearRunPromptParam}
              onViewProposals={openProposalsForRun}
            />
          ) : mode === "proposals" ? (
            <ProposalsPanel
              code={code}
              runFilter={proposalRunFilter}
              onClearRunFilter={clearProposalRunFilter}
            />
          ) : mode === "ask" ? (
            <div>
              {!profiles.isPending && enabledProfiles.length === 0 && primaryReadyAgent && (
                <Alert
                  type="success"
                  showIcon
                  style={{ marginBottom: 10 }}
                  message={`${primaryReadyAgent.display_name} is installed and signed in.`}
                  description={
                    <span>
                      Direct Q&amp;A uses an API-key or Ollama provider, while{" "}
                      <strong>{primaryReadyAgent.display_name}</strong> runs with full sandboxed case tools in{" "}
                      <strong>Agent runs</strong>. Type a prompt below or open Agent runs directly.
                    </span>
                  }
                  action={
                    <Button size="small" type="primary" onClick={() => sendToAgentRuns()}>
                      Use {primaryReadyAgent.display_name}
                    </Button>
                  }
                />
              )}
              {!profiles.isPending && enabledProfiles.length === 0 && !primaryReadyAgent && (
                <Alert
                  type="info"
                  showIcon
                  style={{ marginBottom: 10 }}
                  message="No AI provider is configured yet."
                  description={
                    <span>
                      Configure a local or API-key hosted provider in{" "}
                      <Link to="/settings?section=ai-providers">Settings → AI providers</Link>, or install and sign in
                      to a managed agent CLI in{" "}
                      <Link to="/settings?section=ai-agents">Settings → AI agents</Link>.
                    </span>
                  }
                />
              )}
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
                      if (enabledProfiles.length === 0 && primaryReadyAgent) {
                        sendToAgentRuns();
                      } else {
                        askMut.mutate();
                      }
                    }
                  }}
                />
                <div className="ai-form-row">
                  {enabledProfiles.length > 0 && (
                    <AiModelSelector
                      mode="profile"
                      size="small"
                      profiles={profiles.data}
                      value={{
                        profileId: activeProfile?.id ?? null,
                        modelId: askModelId,
                        reasoningEffort: askReasoningEffort,
                        fastMode: askFastMode,
                      }}
                      onChange={(next) => {
                        setSelectedProfileId(next.profileId);
                        setAskModelId(next.modelId);
                        setAskReasoningEffort(next.reasoningEffort);
                        setAskFastMode(Boolean(next.fastMode));
                      }}
                    />
                  )}
                  <Button
                    type="primary"
                    size="small"
                    icon={<SendOutlined />}
                    disabled={!questionText.trim()}
                    loading={askMut.isPending}
                    onClick={() => {
                      if (enabledProfiles.length === 0 && primaryReadyAgent) {
                        sendToAgentRuns();
                      } else {
                        askMut.mutate();
                      }
                    }}
                  >
                    {enabledProfiles.length === 0 && primaryReadyAgent
                      ? `Continue in ${primaryReadyAgent.display_name}`
                      : "Ask"}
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

                  {isInFlight(activeQuestion.status) && (
                    <div
                      style={{
                        marginTop: 10,
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        fontSize: 13,
                      }}
                    >
                      <Spin size="small" />
                      <span>
                        {activeQuestion.status === "queued"
                          ? "Queued — waiting for the background AI worker…"
                          : "Running — generating a cited answer from scoped passages…"}
                      </span>
                    </div>
                  )}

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
                  aria-label="Show"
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
