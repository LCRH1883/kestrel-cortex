import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Radio, Spin, Switch } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { DisplayIcon, PlayCircleOutlined, SafetyCertificateOutlined } from "@caseorg/ui/icons";
import { agentAuthMethod, agentReady, canStartAgentRun, confinementBadgeLabel, confinementWords } from "./agentRuns";
import { AiModelSelector, loadSavedModelChoice } from "./AiModelSelector";
import type { AgentRegistryEntry, AgentRun, ManagedAgentId, ReasoningEffort } from "./types";

interface AgentSettings {
  config: { allow_scratch_file_tools: boolean; allow_web_search: boolean; persist_cli_sessions: boolean };
}

/** Which agent, the task in words, and the options this computer allows. */
export function AgentTaskForm({ code, agents, loading, initialPrompt, onConsumeInitialPrompt, onStarted }: {
  code: string;
  agents: AgentRegistryEntry[];
  loading: boolean;
  initialPrompt?: string | null;
  onConsumeInitialPrompt: () => void;
  onStarted: (run: AgentRun) => void;
}) {
  const qc = useQueryClient();
  const [agentId, setAgentId] = useState<ManagedAgentId | null>(null);
  const [model, setModel] = useState<{ modelId: string; reasoningEffort: ReasoningEffort; fastMode: boolean }>(
    { modelId: "", reasoningEffort: "", fastMode: false });
  const [prompt, setPrompt] = useState(() => (initialPrompt ?? "").trim());
  const [showOptions, setShowOptions] = useState(false);
  const [wanted, setWanted] = useState({ files: false, web: false, keep: false });

  const settings = useQuery({ queryKey: ["settings-ai-agents"], queryFn: () => api<AgentSettings>("settings/ai-agents") });
  const allowed = {
    files: !!settings.data?.config.allow_scratch_file_tools,
    web: !!settings.data?.config.allow_web_search,
    keep: !!settings.data?.config.persist_cli_sessions,
  };
  const on = { files: allowed.files && wanted.files, web: allowed.web && wanted.web, keep: allowed.keep && wanted.keep };

  const agent =
    agents.find((a) => a.id === agentId) ??
    agents.find((a) => agentReady(a).tone === "ok") ??
    agents.find((a) => a.available) ??
    agents[0] ??
    null;
  const activeId: ManagedAgentId = agent?.id ?? "claude";
  useEffect(() => {
    setModel(loadSavedModelChoice(`agent:${activeId}`) ?? { modelId: "", reasoningEffort: "", fastMode: false });
  }, [activeId]);

  useEffect(() => {
    const clean = (initialPrompt ?? "").trim();
    if (!clean) return;
    setPrompt(clean);
    onConsumeInitialPrompt();
  }, [initialPrompt, onConsumeInitialPrompt]);

  const start = useMutation({
    mutationFn: () =>
      api<AgentRun>(`proceedings/${code}/ai/runs`, {
        method: "POST",
        body: JSON.stringify({
          agent_id: activeId,
          model_id: model.modelId.trim(),
          reasoning_effort: model.reasoningEffort,
          fast_mode: model.fastMode,
          prompt: prompt.trim(),
          auth_method: agentAuthMethod(agent),
          allow_file_tools: on.files,
          allow_web_search: on.web,
          persist_session: on.keep,
        }),
      }),
    onSuccess: async (run) => {
      setPrompt("");
      qc.setQueryData(["ai-agent-run", code, run.run_id], run);
      onStarted(run);
      await qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    },
  });

  const check = canStartAgentRun(agent, prompt, on.files);
  const held = agent && (on.files && agent.enforcement.scratch_file_tools
    ? agent.enforcement.scratch_file_tools
    : agent.enforcement.case_tools_only);
  const turnedOn = Object.values(on).filter(Boolean).length;
  const option = (key: keyof typeof wanted, label: string) => (
    <label className="runs-option" title={allowed[key] ? undefined : "Turned off in Agent settings"}>
      <Switch size="small" checked={on[key]} disabled={!allowed[key]} onChange={(v) => setWanted({ ...wanted, [key]: v })} />
      <span>{label}{allowed[key] ? null : <span className="runs-quiet"> · off in Agent settings</span>}</span>
    </label>
  );

  return (
    <section className="runs-form" aria-label="New task">
      <div className="runs-agents">
        <span id="runs-agent-label" className="runs-quiet">Agent</span>
        <Radio.Group aria-labelledby="runs-agent-label" value={agent?.id} onChange={(e) => setAgentId(e.target.value)}>
          {agents.map((a) => {
            const ready = agentReady(a);
            return (
              <Radio key={a.id} value={a.id} title={a.installed_version ? `Version ${a.installed_version}` : undefined}>
                <strong>{a.display_name}</strong> <span className={`runs-ready runs-ready--${ready.tone}`}>{ready.words}</span>
              </Radio>
            );
          })}
        </Radio.Group>
        {loading && <Spin size="small" />}
      </div>
      <div className="runs-box">
        <Input.TextArea
          aria-label="Task for the agent"
          variant="borderless"
          autoSize={{ minRows: 2, maxRows: 10 }}
          placeholder="What should the agent look for in this case?"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />
        <div className="runs-tools">
          <Button type="text" icon={<DisplayIcon aria-hidden />} aria-expanded={showOptions} onClick={() => setShowOptions(!showOptions)}>
            Options{turnedOn > 0 && !showOptions ? ` · ${turnedOn} on` : ""}
          </Button>
          <AiModelSelector
            mode="agent"
            agents={agents}
            value={{ agentId: activeId, ...model }}
            onChange={({ agentId: id, fastMode, ...next }) => {
              setAgentId(id);
              setModel({ ...next, fastMode: !!fastMode });
            }}
          />
          <Button type="primary" className="runs-start" icon={<PlayCircleOutlined aria-hidden />} disabled={!check.ok}
            loading={start.isPending} onClick={() => start.mutate()}>
            Start run
          </Button>
        </div>
      </div>
      <div className="runs-under">
        {showOptions && (
          <>
            {option("files", "Scratch file tools")}
            {option("web", "Web search")}
            {option("keep", "Keep the session")}
          </>
        )}
        {held && (
          <span className="runs-held" title={held.detail || confinementBadgeLabel(held.enforced_by)}>
            <SafetyCertificateOutlined aria-hidden /> {confinementWords(held.enforced_by)}
          </span>
        )}
      </div>
      {!check.ok && prompt.trim() && <p className="runs-note" role="status">{check.reason}</p>}
      {start.isError && <Alert type="error" showIcon title="Could not start the run" description={start.error.message} />}
    </section>
  );
}
