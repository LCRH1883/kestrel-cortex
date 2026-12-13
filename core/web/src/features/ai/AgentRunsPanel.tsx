import {
  ExclamationCircleOutlined,
  PlayCircleOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select, Space, Spin, Switch } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "@caseorg/api-client/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import {
  canStartAgentRun,
  confinementBadgeLabel,
  isAgentRunInFlight,
  runStatusLabel,
  validatePrivilegeOverrideInput,
} from "./agentRuns";
import { AiModelSelector, loadSavedModelChoice } from "./AiModelSelector";
import type {
  AgentRegistryEntry,
  AgentRun,
  ManagedAgentId,
  ReasoningEffort,
} from "./types";

interface EvidencePickerRow {
  id: number;
  label: string;
  title: string;
  flags?: string[];
}

interface AgentRuntimeSettingsResp {
  config: {
    allow_scratch_file_tools: boolean;
    allow_web_search: boolean;
    persist_cli_sessions: boolean;
  };
}

export function AgentRunsPanel({
  code,
  initialPrompt,
  onConsumeInitialPrompt,
  onViewProposals,
}: {
  code: string;
  initialPrompt?: string | null;
  onConsumeInitialPrompt?: () => void;
  onViewProposals?: (runId: string) => void;
}) {
  const qc = useQueryClient();

  const [selectedAgentId, setSelectedAgentId] = useState<ManagedAgentId | null>(null);
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("");
  const [fastMode, setFastMode] = useState(false);
  const [prompt, setPrompt] = useState(() => (initialPrompt ?? "").trim());
  const [allowFileTools, setAllowFileTools] = useState(false);
  const [allowWebSearch, setAllowWebSearch] = useState(false);
  const [persistSession, setPersistSession] = useState(false);

  // Per-run privilege override state
  const [overrideActive, setOverrideActive] = useState(false);
  const [overrideModalOpen, setOverrideModalOpen] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideItemIds, setOverrideItemIds] = useState<number[]>([]);
  const [overrideModalError, setOverrideModalError] = useState<string | null>(null);

  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const registry = useQuery({
    queryKey: ["ai-agent-registry"],
    queryFn: () => api<{ agents: AgentRegistryEntry[] }>("ai/agents/registry"),
  });

  const runtimeSettings = useQuery({
    queryKey: ["settings-ai-agents"],
    queryFn: () => api<AgentRuntimeSettingsResp>("settings/ai-agents"),
  });

  const runs = useQuery({
    queryKey: ["ai-agent-runs", code],
    queryFn: () => api<AgentRun[]>(`proceedings/${code}/ai/runs`),
  });

  const evidence = useQuery({
    queryKey: ["evidence-picker", code, "all"],
    queryFn: () => api<EvidencePickerRow[]>(`proceedings/${code}/evidence?area=all`),
    enabled: overrideModalOpen,
  });

  const agents = registry.data?.agents ?? [];
  const preferredAgent =
    agents.find((a) => a.available && Boolean(a.auth?.signed_in || a.has_api_key || a.api_key_present)) ??
    agents.find((a) => a.available) ??
    agents[0] ??
    null;
  const selectedAgent =
    (selectedAgentId ? agents.find((a) => a.id === selectedAgentId) : null) ?? preferredAgent;

  const activeAgentId: ManagedAgentId = selectedAgent?.id ?? "claude";
  useEffect(() => {
    const saved = loadSavedModelChoice(`agent:${activeAgentId}`);
    setModelId(saved?.modelId ?? "");
    setReasoningEffort(saved?.reasoningEffort ?? "");
    setFastMode(saved?.fastMode ?? false);
  }, [activeAgentId]);

  useEffect(() => {
    const clean = (initialPrompt ?? "").trim();
    if (clean) {
      setPrompt(clean);
      onConsumeInitialPrompt?.();
    }
  }, [initialPrompt, onConsumeInitialPrompt]);

  const listedRun =
    runs.data?.find((r) => r.run_id === selectedRunId) ?? runs.data?.[0] ?? null;

  const activeRunId = listedRun?.run_id ?? null;

  const detailQuery = useQuery({
    queryKey: ["ai-agent-run", code, activeRunId],
    queryFn: () => api<AgentRun>(`proceedings/${code}/ai/runs/${activeRunId}`),
    enabled: Boolean(activeRunId),
    refetchInterval: (query) => (isAgentRunInFlight(query.state.data?.status) ? 1500 : false),
  });

  const activeRun =
    detailQuery.data && detailQuery.data.run_id === activeRunId
      ? detailQuery.data
      : listedRun;

  useEffect(() => {
    const polled = detailQuery.data;
    if (
      polled &&
      listedRun &&
      polled.run_id === listedRun.run_id &&
      !isAgentRunInFlight(polled.status) &&
      listedRun.status !== polled.status
    ) {
      qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    }
  }, [detailQuery.data, listedRun, qc, code]);

  const cfg = runtimeSettings.data?.config;
  const hostAllowsFileTools = Boolean(cfg?.allow_scratch_file_tools);
  const hostAllowsWebSearch = Boolean(cfg?.allow_web_search);
  const hostAllowsPersist = Boolean(cfg?.persist_cli_sessions);

  const startMut = useMutation({
    mutationFn: () => {
      const targetId = selectedAgent?.id ?? "claude";
      const useSubscription = Boolean(
        selectedAgent?.auth?.signed_in && !(selectedAgent?.has_api_key || selectedAgent?.api_key_present),
      );
      return api<AgentRun>(`proceedings/${code}/ai/runs`, {
        method: "POST",
        body: JSON.stringify({
          agent_id: targetId,
          model_id: modelId.trim(),
          reasoning_effort: reasoningEffort,
          fast_mode: fastMode,
          prompt: prompt.trim(),
          auth_method: useSubscription ? "subscription" : "api_key",
          allow_file_tools: hostAllowsFileTools && allowFileTools,
          allow_web_search: hostAllowsWebSearch && allowWebSearch,
          persist_session: hostAllowsPersist && persistSession,
          privilege_override: overrideActive
            ? {
                reason: overrideReason.trim(),
                evidence_item_ids: overrideItemIds,
              }
            : null,
        }),
      });
    },
    onSuccess: (run) => {
      setSubmitError(null);
      setPrompt("");
      setOverrideActive(false);
      setOverrideReason("");
      setOverrideItemIds([]);
      setSelectedRunId(run.run_id);
      qc.setQueryData(["ai-agent-run", code, run.run_id], run);
      qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    },
    onError: (err) => {
      if (err instanceof ApiError) setSubmitError(err.message);
      else setSubmitError(String(err));
    },
  });

  const cancelMut = useMutation({
    mutationFn: (runId: string) =>
      api<AgentRun>(`proceedings/${code}/ai/runs/${runId}/cancel`, { method: "POST" }),
    onSuccess: (run) => {
      qc.setQueryData(["ai-agent-run", code, run.run_id], run);
      qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    },
  });

  const startCheck = canStartAgentRun(
    selectedAgent,
    prompt,
    hostAllowsFileTools && allowFileTools,
  );

  const handleOverrideToggle = (checked: boolean) => {
    if (checked) {
      setOverrideModalError(null);
      setOverrideModalOpen(true);
    } else {
      setOverrideActive(false);
      setOverrideReason("");
      setOverrideItemIds([]);
    }
  };

  const confirmOverrideModal = () => {
    const check = validatePrivilegeOverrideInput(overrideReason, overrideItemIds);
    if (!check.ok) {
      setOverrideModalError(check.error);
      return;
    }
    setOverrideModalError(null);
    setOverrideActive(true);
    setOverrideModalOpen(false);
  };

  return (
    <div className="ai-runs-layout">
      <div className="ai-runs-composer">
        <div className="ai-runs-agents" role="radiogroup" aria-label="Managed agent">
          {agents.map((a) => {
            const effCheck =
              hostAllowsFileTools && allowFileTools && a.enforcement.scratch_file_tools
                ? a.enforcement.scratch_file_tools
                : a.enforcement.case_tools_only;
            const selected = selectedAgent?.id === a.id;
            const signedIn = Boolean(a.auth?.signed_in || a.has_api_key || a.api_key_present);
            return (
              <button
                key={a.id}
                type="button"
                className={`ai-agent-opt ${selected ? "ai-agent-opt-selected" : ""}`}
                onClick={() => setSelectedAgentId(a.id)}
              >
                <div className="ai-agent-opt-head">
                  <strong>{a.display_name}</strong>
                  <span className={`ai-badge ${a.available ? "ai-badge-local" : "ai-badge-rejected"}`}>
                    {a.available ? (a.installed_version ? `v${a.installed_version}` : "Available") : "Not installed"}
                  </span>
                </div>
                <div className="ai-agent-opt-meta">
                  <span
                    className={`ai-badge ${
                      effCheck.enforced_by === "os-sandbox"
                        ? "ai-badge-local"
                        : effCheck.enforced_by === "cli-flags"
                          ? "ai-badge-candidate"
                          : "ai-badge-rejected"
                    }`}
                  >
                    {confinementBadgeLabel(effCheck.enforced_by)}
                  </span>
                  <span className="muted" style={{ fontSize: 11 }}>
                    {signedIn ? "Signed in" : "Not signed in"}
                  </span>
                </div>
              </button>
            );
          })}
          {registry.isPending && <Spin size="small" />}
        </div>

        <Input.TextArea
          rows={3}
          placeholder={`Give the sandboxed agent a scoped task for proceeding ${code}…`}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />

        <div className="ai-runs-toggles">
          <label className="ai-toggle-item" title={hostAllowsFileTools ? "" : "Disabled in Settings → AI agents & storage"}>
            <Switch
              size="small"
              checked={hostAllowsFileTools && allowFileTools}
              disabled={!hostAllowsFileTools}
              onChange={setAllowFileTools}
            />
            <span>Scratch file tools</span>
          </label>
          <label className="ai-toggle-item" title={hostAllowsWebSearch ? "" : "Disabled in Settings → AI agents & storage"}>
            <Switch
              size="small"
              checked={hostAllowsWebSearch && allowWebSearch}
              disabled={!hostAllowsWebSearch}
              onChange={setAllowWebSearch}
            />
            <span>Web search</span>
          </label>
          <label className="ai-toggle-item" title={hostAllowsPersist ? "" : "Disabled in Settings → AI agents & storage"}>
            <Switch
              size="small"
              checked={hostAllowsPersist && persistSession}
              disabled={!hostAllowsPersist}
              onChange={setPersistSession}
            />
            <span>Persist session</span>
          </label>
          <label className="ai-toggle-item">
            <Switch
              size="small"
              checked={overrideActive}
              onChange={handleOverrideToggle}
            />
            <span>Allow privileged items for this run</span>
          </label>
          <Link to="/settings?section=ai-agents" style={{ fontSize: 12, marginLeft: "auto" }}>
            Agent settings
          </Link>
        </div>

        {overrideActive && (
          <Alert
            type="warning"
            showIcon
            icon={<ExclamationCircleOutlined />}
            message={`Privilege override armed for ${overrideItemIds.length} item(s) — this run only`}
            description={`Reason: ${overrideReason}. Sealed and ungranted items are never included.`}
          />
        )}

        {submitError && (
          <Alert type="error" showIcon message="Could not start agent run" description={submitError} />
        )}

        <div className="ai-form-row">
          <AiModelSelector
            mode="agent"
            size="small"
            agents={agents}
            value={{
              agentId: activeAgentId,
              modelId,
              reasoningEffort,
              fastMode,
            }}
            onChange={(next) => {
              setSelectedAgentId(next.agentId);
              setModelId(next.modelId);
              setReasoningEffort(next.reasoningEffort);
              setFastMode(Boolean(next.fastMode));
            }}
          />
          <Button
            type="primary"
            size="small"
            icon={<PlayCircleOutlined />}
            disabled={!startCheck.ok}
            loading={startMut.isPending}
            onClick={() => startMut.mutate()}
          >
            Start run
          </Button>
          {!startCheck.ok && prompt.trim() && (
            <span className="muted" style={{ fontSize: 12 }}>
              {startCheck.reason}
            </span>
          )}
        </div>
      </div>

      <div className="ai-runs-body">
        <div className="ai-runs-list">
          <PanelSection title="Recent runs" count={runs.data?.length ?? 0}>
            {(runs.data ?? []).map((r) => (
              <ListRow
                key={r.run_id}
                selected={activeRun?.run_id === r.run_id}
                title={r.prompt}
                secondary={`${r.agent_id} · ${runStatusLabel(r.status)} · ${r.event_count} events${
                  (r.proposal_count ?? 0) > 0 ? ` · ${r.proposal_count} proposals` : ""
                }`}
                trailing={
                  r.privilege_override ? (
                    <span className="ai-badge ai-badge-hosted">override</span>
                  ) : undefined
                }
                onClick={() => setSelectedRunId(r.run_id)}
              />
            ))}
            {(runs.data?.length ?? 0) === 0 && (
              <div className="muted" style={{ fontSize: 12 }}>
                No agent runs yet for this proceeding.
              </div>
            )}
          </PanelSection>
        </div>

        <div className="ai-runs-transcript">
          {activeRun ? (
            <>
              <div className="ai-runs-header">
                <Space wrap size={6}>
                  <strong>{activeRun.agent_id}</strong>
                  <span className={`ai-badge ai-badge-${activeRun.status === "completed" ? "approved" : activeRun.status === "failed" || activeRun.status === "cancelled" || activeRun.status === "refused" ? "rejected" : "candidate"}`}>
                    {runStatusLabel(activeRun.status)}
                  </span>
                  {activeRun.enforced_by && (
                    <span className="ai-badge">
                      {confinementBadgeLabel(activeRun.enforced_by)}
                    </span>
                  )}
                  <span className="ai-mono">{activeRun.run_id}</span>
                </Space>
                <Space size={6}>
                  {onViewProposals && (activeRun.proposal_count ?? 0) > 0 && (
                    <Button
                      size="small"
                      onClick={() => onViewProposals(activeRun.run_id)}
                    >
                      View proposals ({activeRun.proposal_count})
                    </Button>
                  )}
                  {isAgentRunInFlight(activeRun.status) && (
                    <Button
                      danger
                      size="small"
                      icon={<StopOutlined />}
                      loading={cancelMut.isPending}
                      onClick={() => cancelMut.mutate(activeRun.run_id)}
                    >
                      Cancel run
                    </Button>
                  )}
                </Space>
              </div>

              {activeRun.privilege_override && (
                <Alert
                  type="warning"
                  showIcon
                  style={{ marginBottom: 8 }}
                  message={`Per-run privilege override active (${activeRun.privilege_override.evidence_item_ids.length} item(s))`}
                  description={`Recorded by ${activeRun.privilege_override.user}: ${activeRun.privilege_override.reason}`}
                />
              )}

              <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>
                Prompt: {activeRun.prompt}
              </div>

              {isAgentRunInFlight(activeRun.status) && (
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8, fontSize: 12 }}>
                  <Spin size="small" />
                  <span>Polling live transcript every 1.5s…</span>
                </div>
              )}

              {activeRun.error_detail && (
                <Alert
                  type="error"
                  showIcon
                  style={{ marginBottom: 8 }}
                  message="Run error"
                  description={activeRun.error_detail}
                />
              )}

              {activeRun.final_answer && (
                <div className="ai-answer" style={{ marginTop: 4 }}>
                  <div className="ps-title">Final answer</div>
                  <div className="ai-answer-text">{activeRun.final_answer}</div>
                </div>
              )}

              <div className="ai-events-list">
                <div className="ps-title">Transcript ({activeRun.events?.length ?? activeRun.event_count})</div>
                {(activeRun.events ?? []).map((ev) => (
                  <div key={ev.id} className={`ai-event-row ai-event-${ev.kind}`}>
                    <span className="ai-mono">#{ev.seq}</span>
                    <span className="ai-badge">{ev.kind}</span>
                    <span className="ai-event-summary">{ev.summary || "—"}</span>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="muted" style={{ fontSize: 12 }}>
              Start an agent run above or select a previous run to inspect its live transcript.
            </div>
          )}
        </div>
      </div>

      <Modal
        title="Allow privileged items for this run"
        open={overrideModalOpen}
        onOk={confirmOverrideModal}
        onCancel={() => setOverrideModalOpen(false)}
        okText="Record override for this run"
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="One-run, append-only privilege override"
          description="Selected privileged items will be readable by this single cloud agent run via its short-lived MCP token. Sealed and ungranted items are NEVER included and will be refused."
        />
        {overrideModalError && (
          <Alert type="error" showIcon style={{ marginBottom: 10 }} message={overrideModalError} />
        )}
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
              Written reason (recorded in append-only audit log)
            </div>
            <Input.TextArea
              rows={2}
              placeholder="Explain why this run needs access to the selected privileged items…"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
            />
          </div>
          <div>
            <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
              Evidence items in proceeding {code}
            </div>
            <Select
              mode="multiple"
              style={{ width: "100%" }}
              placeholder="Select evidence items to include"
              loading={evidence.isPending}
              value={overrideItemIds}
              onChange={(vals) => setOverrideItemIds(vals)}
              optionFilterProp="label"
              options={(evidence.data ?? []).map((item) => ({
                value: item.id,
                label: `${item.label} — ${item.title || "(untitled)"}${item.flags?.length ? ` [${item.flags.join(", ")}]` : ""}`,
              }))}
            />
          </div>
          <Checkbox checked disabled>
            I understand this override applies only to this run and cannot be edited or deleted once recorded.
          </Checkbox>
        </div>
      </Modal>
    </div>
  );
}
