import { api } from "@caseorg/api-client/api";
import { CheckOutlined, ExclamationOutlined, LoadingOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Popover } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import "./aiActivity.css";
import { activityRows, activitySummary, inFlight, type ActivityRow } from "./aiTabWords";
import type { AgentRun, AiQuestion } from "./types";
import { agentRunsUrl } from "./aiLinks";

/**
 * AI activity in the sidebar: shown only while an AI job of the open case runs or has just finished (questions
 * asked from the AI view and agent runs). The list says what each job is, who does it and its state in words,
 * with Stop (a question still waiting, or a live agent run), Ask again (a failed or stopped question) and Open.
 * It reads the same queries as the AI view, so both stay in step.
 */
export function AiActivity({ code, onOpenAnswer, jobs, collapsed }: {
  code: string;
  onOpenAnswer: (questionId: number) => void;
  jobs?: ActivityRow[];
  /** Icon only, in the collapsed sidebar. */
  collapsed?: boolean;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(t);
  }, []);

  const questions = useQuery({
    queryKey: ["ai-questions", code],
    queryFn: () => api<AiQuestion[]>(`proceedings/${code}/ai/questions`),
    refetchInterval: (q) => ((q.state.data ?? []).some((x) => inFlight(x.status)) ? 3000 : 30_000),
  });
  const runs = useQuery({
    queryKey: ["ai-agent-runs", code],
    queryFn: () => api<AgentRun[]>(`proceedings/${code}/ai/runs`),
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => r.status === "queued" || r.status === "running") ? 3000 : 30_000),
  });
  const rows = activityRows(questions.data ?? [], runs.data ?? [], now, undefined, jobs);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["ai-questions", code] });
    qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
  };
  const stop = useMutation({
    mutationFn: (r: ActivityRow) =>
      r.kind === "question"
        ? api(`proceedings/${code}/ai/questions/${r.id}/cancel`, { method: "POST" })
        : api(`proceedings/${code}/ai/runs/${r.id}/cancel`, { method: "POST" }),
    onSuccess: refresh,
    onError: (e) => message.error((e as Error).message),
  });
  const retry = useMutation({
    mutationFn: (r: ActivityRow) => {
      const q = questions.data?.find((x) => x.id === r.id);
      if (!q?.profile_id || !q.destination) throw new Error("Choose the AI service again in the AI tab.");
      return api<AiQuestion>(`proceedings/${code}/ai/questions`, {
        method: "POST",
        body: JSON.stringify({ question: q.question, profile_id: q.profile_id, destination: q.destination,
          labels: q.scope_labels, model_id: q.model_id, reasoning_effort: q.reasoning_effort, fast_mode: q.fast_mode }),
      });
    },
    onSuccess: refresh,
    onError: (e) => message.error((e as Error).message),
  });

  if (!rows.length) return null;
  const summary = activitySummary(rows);
  const running = rows.some((r) => r.running);
  const failed = !running && rows.some((r) => r.failed);
  const openRow = (r: ActivityRow) => {
    setOpen(false);
    if (r.kind === "question") onOpenAnswer(Number(r.id));
    else if (r.kind === "run") navigate(agentRunsUrl(code, { run: String(r.id) }));
    else if (r.href) navigate(r.href);
  };

  const list = (
    <ul className="aia-list" aria-label="AI jobs">
      {rows.map((r) => (
        <li key={r.key} className="aia-row">
          <div className="aia-title" title={r.title}>
            {r.title}
          </div>
          <div className={`aia-meta${r.failed ? " aia-bad" : ""}`}>
            {r.kind === "question" ? "Question" : r.kind === "job" ? "Suggestion job" : "Agent run"} · {r.who} · {r.state}
          </div>
          <div className="aia-actions">
            {r.canStop && (
              <Button size="small" type="link" loading={stop.isPending && stop.variables?.key === r.key} onClick={() => stop.mutate(r)}>
                Stop
              </Button>
            )}
            {r.canRetry && (
              <Button size="small" type="link" loading={retry.isPending && retry.variables?.key === r.key} onClick={() => retry.mutate(r)}>
                Ask again
              </Button>
            )}
            {(r.kind !== "job" || r.href) && (
              <Button size="small" type="link" onClick={() => openRow(r)}>
                {r.kind === "question" ? "Open answer" : r.kind === "job" ? "Review in Inbox" : "Open run"}
              </Button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );

  return (
    <Popover open={open} onOpenChange={setOpen} trigger="click" placement="rightBottom" content={list} title="AI activity">
      <Button
        type="text"
        size="small"
        className={`aia-button${failed ? " aia-bad" : ""}`}
        aria-label={`${summary}. Show AI activity`}
        icon={running ? <LoadingOutlined spin aria-hidden /> : failed ? <ExclamationOutlined aria-hidden /> : <CheckOutlined aria-hidden />}
      >
        {collapsed ? null : summary}
      </Button>
    </Popover>
  );
}
