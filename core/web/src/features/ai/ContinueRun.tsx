import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { agentAuthMethod } from "./agentRuns";
import type { AgentRegistryEntry, AgentRun } from "./types";

/** Send a follow-up to a finished run. It starts a new, linked run; the server checks access again. */
export function ContinueRun({
  code,
  run,
  agent,
  onStarted,
}: {
  code: string;
  run: AgentRun;
  agent: AgentRegistryEntry | undefined;
  onStarted: (run: AgentRun) => void;
}) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const send = useMutation({
    mutationFn: () =>
      api<AgentRun>(`proceedings/${code}/ai/runs/${run.run_id}/continue`, {
        method: "POST",
        body: JSON.stringify({ prompt: text.trim(), auth_method: agentAuthMethod(agent) }),
      }),
    onSuccess: async (next) => {
      setText("");
      qc.setQueryData(["ai-agent-run", code, next.run_id], next);
      // The panel shows a run from the list, so the list has to hold the new one first.
      await qc.invalidateQueries({ queryKey: ["ai-agent-runs", code] });
      onStarted(next);
    },
  });
  return (
    <section className="run-follow">
      <label className="sr-only" htmlFor="agent-follow-up">Continue this run</label>
      <div className="run-follow-row">
        <Input.TextArea
          id="agent-follow-up"
          autoSize={{ minRows: 1, maxRows: 6 }}
          maxLength={12000}
          placeholder="Ask a follow-up about this run"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button disabled={!text.trim()} loading={send.isPending} onClick={() => send.mutate()}>Send follow-up</Button>
      </div>
      <p className="runs-note">Starts a new run with the earlier requests and answers. Access is checked again first.</p>
      {send.error && <Alert type="error" showIcon title="Could not continue this run" description={send.error.message} />}
    </section>
  );
}
