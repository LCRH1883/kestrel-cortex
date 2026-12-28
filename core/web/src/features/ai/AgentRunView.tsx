import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Spin } from "antd";
import type { ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import {
  AiIcon, ArrowRightOutlined, CopyOutlined, ErrorIcon, FileTextOutlined, InfoCircleOutlined, MessageOutlined, SearchOutlined, StopOutlined,
} from "@caseorg/ui/icons";
import { copyText } from "@caseorg/ui/menus/copy";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";
import { canContinueRun, confinementBadgeLabel, confinementWords, isAgentRunInFlight, runStatusLabel, runTitle, runTone } from "./agentRuns";
import { ContinueRun } from "./ContinueRun";
import { LeftOutAll } from "./LeftOutAll";
import type { AgentEventKind, AgentRegistryEntry, AgentRun } from "./types";

const STEP: Record<AgentEventKind, { icon: ReactNode; words: string }> = {
  status: { icon: <InfoCircleOutlined aria-hidden />, words: "State" },
  message: { icon: <MessageOutlined aria-hidden />, words: "Message" },
  tool_call: { icon: <SearchOutlined aria-hidden />, words: "Used a case tool" },
  tool_result: { icon: <FileTextOutlined aria-hidden />, words: "Result" },
  proposal: { icon: <AiIcon aria-hidden />, words: "Suggestion" },
  error: { icon: <ErrorIcon aria-hidden />, words: "Error" },
};

/** One run: how it ended, what it suggests, its answer, and each step it took. */
export function AgentRunView({ code, run, agent, agentName, followUps, onOpenRun, onReview }: {
  code: string;
  run: AgentRun;
  agent: AgentRegistryEntry | undefined;
  agentName: string;
  followUps: AgentRun[];
  onOpenRun: (runId: string) => void;
  onReview: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const cancel = useMutation({
    mutationFn: () => api<AgentRun>(`proceedings/${code}/ai/runs/${run.run_id}/cancel`, { method: "POST" }),
    onSuccess: (next) => {
      qc.setQueryData(["ai-agent-run", code, next.run_id], next);
      qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
    },
    onError: (e) => message.error(e.message),
  });
  const working = isAgentRunInFlight(run.status);
  const title = runTitle(run.prompt);
  const suggestions = run.proposal_count ?? 0;
  const events = run.events ?? [];
  const steps = run.events?.length ?? run.event_count;
  return (
    <article className="run" aria-label={title}>
      <header className="run-head">
        <h2>{title}</h2>
        <StatusChip tone={runTone(run.status)}>{runStatusLabel(run.status)}</StatusChip>
        <span className="run-facts">{agentName} · {formatDateTime(run.created_at)}</span>
        {working && (
          <Button danger icon={<StopOutlined aria-hidden />} loading={cancel.isPending} onClick={() => cancel.mutate()}>
            Cancel run
          </Button>
        )}
      </header>
      {run.prompt.trim() !== title && <p className="run-asked">You asked: {run.prompt}</p>}
      <p className="run-asked">
        {run.enforced_by && <span title={confinementBadgeLabel(run.enforced_by)}>{confinementWords(run.enforced_by)} · </span>}
        Run <span className="id">{run.run_id}</span>
      </p>

      {(run.continues || followUps.length > 0) && (
        <p className="run-links">
          {run.continues && <Button type="link" onClick={() => onOpenRun(run.continues!)}>Continues an earlier run</Button>}
          {followUps.map((r) => (
            <Button key={r.run_id} type="link" onClick={() => onOpenRun(r.run_id)}>Follow-up: {runTitle(r.prompt)}</Button>
          ))}
        </p>
      )}

      {run.privilege_override && (
        <Alert
          type="warning"
          showIcon
          title={`Historical override recorded (${run.privilege_override.evidence_item_ids.length} ${run.privilege_override.evidence_item_ids.length === 1 ? "item" : "items"})`}
          description={`Recorded by ${run.privilege_override.user}: ${run.privilege_override.reason}`}
        />
      )}
      {run.error_detail && <Alert type="error" showIcon title="Run error" description={run.error_detail} />}

      {suggestions > 0 && (
        <div className="run-suggests">
          <AiIcon aria-hidden />
          <span><strong>{suggestions} {suggestions === 1 ? "suggestion" : "suggestions"}</strong> from this run in AI suggestions</span>
          <Button type="link" onClick={onReview}>Review them <ArrowRightOutlined aria-hidden /></Button>
        </div>
      )}

      {working && <p className="run-asked" role="status"><Spin size="small" /> Working. The steps appear here as it goes.</p>}

      <LeftOutAll code={code} places={run.left_out} records={run.left_out_text} some={run.some_left_out} />

      {run.final_answer && (
        <section>
          <div className="run-sub">
            <h3>Answer</h3>
            <Button type="text" size="small" aria-label="Copy the answer" icon={<CopyOutlined aria-hidden />}
              onClick={() => copyText(message, run.final_answer, "Answer")} />
          </div>
          <div className="run-answer">{run.final_answer}</div>
        </section>
      )}

      <section>
        <div className="run-sub"><h3>What it did</h3> <span className="runs-quiet">{steps} {steps === 1 ? "step" : "steps"}</span></div>
        <ol className="run-steps">
          {events.map((e) => (
            <li key={e.id} className={`run-step run-step--${e.kind}`}>
              <span className="run-n num">{e.seq}</span>
              <span className="run-icon" title={STEP[e.kind]?.words}>{STEP[e.kind]?.icon}</span>
              <span className="run-what"><span className="sr-only">{STEP[e.kind]?.words ?? e.kind}: </span>{e.summary || STEP[e.kind]?.words}</span>
              <span className="run-when">{formatTime(e.created_at, { seconds: true })}</span>
            </li>
          ))}
        </ol>
      </section>

      {canContinueRun(run.status) && <ContinueRun code={code} run={run} agent={agent} onStarted={(r) => onOpenRun(r.run_id)} />}
    </article>
  );
}
