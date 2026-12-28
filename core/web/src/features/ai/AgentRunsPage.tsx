import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useCallback, useEffect, useState } from "react";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { DisplayIcon, RobotOutlined } from "@caseorg/ui/icons";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { AgentRunView } from "./AgentRunView";
import { AgentTaskForm } from "./AgentTaskForm";
import { isAgentRunInFlight, runStatusLabel, runTitle, runTone } from "./agentRuns";
import { oldAiUrl } from "./aiLinks";
import type { AgentRegistryEntry, AgentRun } from "./types";
import "./agentRuns.css";

/**
 * Agent runs: a signed-in agent (Claude Code, Codex, Gemini) works on the case with its sandboxed case tools.
 * Reached from the AI view, AI activity in the sidebar, and "hand to an agent" in the reader and worksheets.
 * URL: /c/:code/agents?run=<id>&prompt=<text>. What a run suggests waits in Inbox → AI suggestions.
 */
export function AgentRunsPage() {
  const { code = "" } = useParams();
  return <AgentRuns key={code} code={code} />;
}

function AgentRuns({ code }: { code: string }) {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [chosen, setChosen] = useState<string | null>(params.get("run"));

  const clearPrompt = useCallback(() => {
    setParams((old) => {
      const next = new URLSearchParams(old);
      next.delete("prompt");
      return next;
    }, { replace: true });
  }, [setParams]);

  const registry = useQuery({
    queryKey: ["ai-agent-registry"],
    queryFn: () => api<{ agents: AgentRegistryEntry[] }>("ai/agents/registry"),
  });
  const agents = registry.data?.agents ?? [];
  const runs = useQuery({
    queryKey: ["ai-agent-runs", code],
    queryFn: () => api<AgentRun[]>(`proceedings/${code}/ai/runs`),
  });
  const listed = runs.data?.find((r) => r.run_id === chosen) ?? runs.data?.[0] ?? null;
  const detail = useQuery({
    queryKey: ["ai-agent-run", code, listed?.run_id],
    queryFn: () => api<AgentRun>(`proceedings/${code}/ai/runs/${listed!.run_id}`),
    enabled: !!listed,
    refetchInterval: (q) => (isAgentRunInFlight(q.state.data?.status) ? 1500 : false),
  });
  const run = detail.data && detail.data.run_id === listed?.run_id ? detail.data : listed;

  // The list learns that the open run ended from the run itself, which is asked for more often.
  const ended = detail.data;
  useEffect(() => {
    if (ended && listed && ended.run_id === listed.run_id && !isAgentRunInFlight(ended.status) && listed.status !== ended.status)
      qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
  }, [ended, listed, qc, code]);

  const agentName = (id: string) => agents.find((a) => a.id === id)?.display_name ?? id;
  const list = (
    <div className="runs-list">
      {(runs.data ?? []).map((r) => (
        <ListRow
          key={r.run_id}
          selected={run?.run_id === r.run_id}
          title={`${r.continues ? "Follow-up: " : ""}${runTitle(r.prompt)}`}
          secondary={
            <span className="runs-second">
              <StatusChip tone={runTone(r.status)}>{runStatusLabel(r.status)}</StatusChip>
              {[
                r.proposal_count ? `${r.proposal_count} ${r.proposal_count === 1 ? "suggestion" : "suggestions"}` : "",
                r.privilege_override ? "Override" : "",
                formatDateTime(r.created_at),
              ].filter(Boolean).join(" · ")}
            </span>
          }
          onClick={() => setChosen(r.run_id)}
        />
      ))}
      {runs.data?.length === 0 && <p className="runs-note">No runs in this case yet.</p>}
      {runs.isError && <p className="runs-note" role="alert">Could not load the runs. {runs.error.message}</p>}
    </div>
  );

  return (
    <Workspace
      id="agent-runs"
      left={{ label: "Recent runs", title: <>Recent runs{runs.data ? <span className="ps-count num"> {runs.data.length}</span> : null}</>, content: list }}
    >
      <PageHeader
        title="Agent runs"
        sub="Give an AI agent a task. It can read this case, but not change it."
        actions={
          <Button type="text" icon={<DisplayIcon aria-hidden />} onClick={() => navigate("/settings?section=ai-agents")}>
            Agent settings
          </Button>
        }
      />
      <div className="runs">
        <AgentTaskForm
          code={code}
          agents={agents}
          loading={registry.isPending}
          initialPrompt={params.get("prompt")}
          onConsumeInitialPrompt={clearPrompt}
          onStarted={(r) => setChosen(r.run_id)}
        />
        {run ? (
          <AgentRunView
            key={run.run_id}
            code={code}
            run={run}
            agent={agents.find((a) => a.id === run.agent_id)}
            agentName={agentName(run.agent_id)}
            followUps={(runs.data ?? []).filter((r) => r.continues === run.run_id)}
            onOpenRun={setChosen}
            onReview={() =>
              navigate(
                `/c/${encodeURIComponent(code)}/suggestions?${new URLSearchParams({ from: "proposal", run: run.run_id, show: "all" })}`,
              )
            }
          />
        ) : runs.isSuccess ? (
          <EmptyState icon={<RobotOutlined />} title="No runs yet">
            Write a task above. The answer and every step it took show here.
          </EmptyState>
        ) : null}
      </div>
    </Workspace>
  );
}

/** The retired AI screen's address: send each old link to its new place. */
export function OldAiScreen() {
  const { code = "" } = useParams();
  const [params] = useSearchParams();
  return <Navigate replace to={oldAiUrl(code, params)} />;
}
