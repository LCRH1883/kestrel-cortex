import { RobotOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Space, Spin } from "antd";
import { useEffect, useMemo, useState } from "react";
import { AiModelSelector } from "../../ai/AiModelSelector";
import type { ReasoningEffort } from "../../ai/types";
import { useAiProfiles, useAssistRun, useAssistRuns, useStartAssist, type ChatRef } from "../api";
import type { AssistKind, AssistRun } from "../types";
import { AssistLeftOut } from "./AssistLeftOut";

export const WHERE = { local_ai: "on this computer", hosted_ai: "hosted, outside this computer" } as const;

const OUTCOME = {
  pending: "answer ready: check it and decide",
  accepted: "accepted",
  rejected: "rejected",
  invalid: "the answer failed the checks, so it can't be used",
  failed: "the run failed",
} as const;

/**
 * One question of a kind to an AI about this chat: which AI, the run, and reopening an answer still waiting for a
 * decision (or still coming) when the dialog opens again.
 */
export function useAssistFlow(chat: ChatRef, kind: AssistKind) {
  const profiles = useAiProfiles();
  const enabled = useMemo(() => (profiles.data ?? []).filter((p) => p.enabled), [profiles.data]);
  const [aiId, setAiId] = useState<number | undefined>();
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("");
  const [fastMode, setFastMode] = useState(false);
  const ai = enabled.find((p) => p.id === aiId) ?? enabled.find((p) => p.is_default) ?? enabled[0];
  const start = useStartAssist(chat);
  const [runId, setRunId] = useState<string>();
  const run = useAssistRun(chat, runId);
  const recent = useAssistRuns(chat);
  const open = recent.data?.runs.find((x) => x.kind === kind && x.outcome === "pending" && x.status !== "failed");
  useEffect(() => {
    if (open && runId === undefined) setRunId(open.run_id);
  }, [open?.run_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const ask = () =>
    start.mutate(
      {
        ai_profile: ai?.id ?? null,
        kind,
        model_id: modelId.trim() || undefined,
        reasoning_effort: reasoningEffort || undefined,
        fast_mode: fastMode || undefined,
      },
      { onSuccess: (out) => setRunId(out.run_id) },
    );
  const r = run.data;
  return {
    profiles,
    enabled,
    ai,
    setAiId,
    modelId,
    setModelId,
    reasoningEffort,
    setReasoningEffort,
    fastMode,
    setFastMode,
    start,
    ask,
    runId,
    run: r,
    reset: () => setRunId(undefined),
    working: !!r && (r.status === "queued" || r.status === "running"),
    decidable: r?.status === "done" && r.outcome === "pending" && !!r.proposal,
  };
}

/** Choose the AI and ask. ``sends`` says in plain words what this question sends. */
export function AskPanel({ flow, sends, label = "Ask AI" }: { flow: ReturnType<typeof useAssistFlow>; sends: React.ReactNode; label?: string }) {
  if (flow.profiles.isPending) return <Spin />;
  return (
    <div className="chat-form chat-assist-start">
      <p>{sends}</p>
      {flow.enabled.length === 0 ? (
        <Alert type="info" showIcon title="No AI is set up." description="Add one under AI › Profiles first." />
      ) : (
        <>
          <label>AI &amp; model</label>
          <AiModelSelector
            mode="profile"
            size="small"
            profiles={flow.profiles.data}
            value={{
              profileId: flow.ai?.id ?? null,
              modelId: flow.modelId,
              reasoningEffort: flow.reasoningEffort,
              fastMode: flow.fastMode,
            }}
            onChange={(next) => {
              flow.setAiId(next.profileId ?? undefined);
              flow.setModelId(next.modelId);
              flow.setReasoningEffort(next.reasoningEffort);
              flow.setFastMode(Boolean(next.fastMode));
            }}
          />
          {flow.ai?.destination === "hosted_ai" && (
            <p className="muted chat-small">
              A hosted AI gets this only for chats that may be shared outside (the same check as any other sending);
              privileged or restricted chats are refused or left out.
            </p>
          )}
          <Space>
            <Button type="primary" icon={<RobotOutlined />} loading={flow.start.isPending} onClick={flow.ask} disabled={!flow.ai}>
              {label}
            </Button>
          </Space>
        </>
      )}
      {flow.start.isError && <Alert type="error" showIcon title={flow.start.error.message} />}
    </div>
  );
}

/** Who was asked, where the run is, and the problems found with the answer. */
export function RunHead({
  chat,
  run,
  working,
  onAgain,
  readyText,
}: {
  /** The chat asked about, for links to its messages. */
  chat: ChatRef;
  run: AssistRun;
  working: boolean;
  onAgain: () => void;
  /** What a usable answer means for this kind, when it is not "check it and decide". */
  readyText?: string;
}) {
  const state = run.status === "failed" ? "failed" : run.outcome;
  return (
    <>
      <p className="chat-small">
        Asked <b>{run.ai_profile}</b> ({run.model}, {WHERE[run.destination]}) ·{" "}
        <span className="chat-status">
          <span className={`dot ${working ? "m-running" : state === "failed" || state === "invalid" ? "m-warn" : "m-ok"}`} aria-hidden />
          {working ? "waiting for the answer…" : state === "pending" && readyText ? readyText : OUTCOME[state]}
        </span>
      </p>
      <AssistLeftOut chat={chat} left={run.checks.left_out} />
      {run.status === "failed" && <Alert type="error" showIcon title={run.error} />}
      {run.problems.length > 0 && (
        <ul className="chat-warnings" aria-label="Problems with the answer">
          {run.problems.map((p, i) => (
            <li key={i}>
              <span className="dot m-warn" aria-hidden />
              <span>{p}</span>
            </li>
          ))}
        </ul>
      )}
      {(run.status === "failed" || run.outcome === "invalid" || run.outcome === "rejected") && (
        <Button onClick={onAgain}>Ask again</Button>
      )}
    </>
  );
}

/** Exactly what was sent, with the hash the run log keeps. */
export function SentDetails({ run, what }: { run: AssistRun; what: string }) {
  return (
    <details className="chat-assist-sent">
      <summary>
        What was sent ({run.masked_sample.split("\n").length} lines, {what})
      </summary>
      <pre className="mono">{run.masked_sample}</pre>
      <p className="muted chat-small">
        sha256 of the whole request: <span className="mono">{run.input_sha256}</span>
      </p>
    </details>
  );
}
