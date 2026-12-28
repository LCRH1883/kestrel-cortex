import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import "./answerIndex.css";
import type { AiProfile, ReindexResult } from "./types";

const OFFLINE = "offline";

/**
 * Settings → Meaning search: prepare a case's passages for AI answers (the AI view finds the passages it quotes
 * with these). It used to be "Reindex embeddings" on the AI screen. Uses a model on this computer, or the app's own
 * offline method; passages are not sent anywhere.
 */
export function AiAnswerIndex({ code }: { code: string }) {
  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<(AiProfile & { can_reindex?: boolean })[]>("ai/profiles"),
  });
  const local = (profiles.data ?? []).filter((p) => p.enabled && p.can_reindex);
  const [choice, setChoice] = useState<string>(OFFLINE);
  const run = useMutation({
    mutationFn: () =>
      api<ReindexResult & { fallback_count: number }>(`proceedings/${encodeURIComponent(code)}/ai/reindex-embeddings`, {
        method: "POST",
        body: JSON.stringify({ profile_id: choice === OFFLINE ? null : Number(choice) }),
      }),
  });
  const r = run.data;
  return (
    <PanelSection title="Passages for AI answers">
      <div className="ansx">
        <p className="ansx-note">
          The AI view quotes the passages that best match a question. Prepare them again after adding evidence.
          This runs on this computer; nothing is sent anywhere.
        </p>
        <div className="ansx-row">
          <Select
            aria-label="How to prepare the passages"
            className="ansx-how"
            value={choice}
            onChange={setChoice}
            loading={profiles.isPending}
            options={[
              { value: OFFLINE, label: "The app's own method (no model)" },
              ...local.map((p) => ({ value: String(p.id), label: `Local model · ${p.name} · ${p.embedding_model_id}` })),
            ]}
          />
          <Button loading={run.isPending} onClick={() => run.mutate()}>
            Prepare passages
          </Button>
        </div>
        {run.isError && <Alert type="error" showIcon title={`Could not prepare the passages. ${run.error.message}`} />}
        {r && (
          <p role="status">
            Prepared {r.blocks_indexed} {r.blocks_indexed === 1 ? "passage" : "passages"} and {r.snippets_indexed} accepted{" "}
            {r.snippets_indexed === 1 ? "quote" : "quotes"} ({r.model_id}).
            {r.fallback_count > 0 && ` The local model was not available, so ${r.fallback_count} used the app's own method.`}
          </p>
        )}
      </div>
    </PanelSection>
  );
}
