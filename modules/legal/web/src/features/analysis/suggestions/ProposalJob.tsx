import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { claimUrl, draftUrl } from "@caseorg/ui/links/urls";
import type { AiProfile } from "@caseorg/core-web/features/ai/types";
import { destinationWords, errorText, sgApi, sgKeys } from "./api";
import type { SuggestionRun } from "./types";
import { inboxKindUrl, jobRunLine, latestJobRun } from "./proposalJobWords";
import "./suggestions.css";

export interface ProposalJobProps {
  code: string;
  /** The run's scope: which job (e.g. "deadlines") and what it looks at (e.g. "COR-0016"). */
  kind: string;
  id: string;
  /** The server call that queues the run; gets the chosen AI service and the optional instructions. */
  start: (profileId: number | undefined, instructions: string | undefined) => Promise<SuggestionRun>;
  button: string;
  /** What the job reads and suggests, before "The text goes to …". */
  explain: ReactNode;
  noun: [string, string];
  /** The Inbox kind its finds are listed under, e.g. "Deadline or court date". */
  inboxKind: string;
  /** What the job needs an AI service for, e.g. "Finding deadlines". */
  needs: string;
  busy?: string;
  /** Where the button to open this was already pressed: start with the questions. */
  open?: boolean;
  /** The server chose what does this and always asks the same: nothing to choose and no instructions. */
  model?: { name: string; built_in: boolean };
}

/**
 * An AI view job that runs in the worker and leaves AI proposals in Inbox → AI suggestions: a button, then the AI
 * service and what is sent, optional instructions, Start; then the latest run in words and a link to what it found.
 */
export function ProposalJob(p: ProposalJobProps) {
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["ai-profiles"], queryFn: () => api<AiProfile[]>("ai/profiles"), staleTime: 60_000, enabled: !p.model });
  const usable = (profiles.data ?? []).filter((x) => x.enabled);
  const [profileId, setProfileId] = useState<number>();
  const profile = usable.find((x) => x.id === profileId) ?? usable.find((x) => x.is_default) ?? usable[0];
  const [instructions, setInstructions] = useState("");
  const [asked, setAsked] = useState(!!p.open);

  const runs = useQuery({
    queryKey: sgKeys.runs(p.code),
    queryFn: () => sgApi.runs(p.code),
    retry: false,
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => r.status === "queued" || r.status === "running") ? 3000 : false),
  });
  const latest = latestJobRun(runs.data ?? [], p.kind, p.id);
  const active = latest?.status === "queued" || latest?.status === "running";
  // When a run ends, the Inbox list and counts change.
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) void qc.invalidateQueries({ queryKey: ["inbox-suggestions", p.code] });
    wasActive.current = active;
  }, [active, p.code, qc]);

  const start = useMutation({
    mutationFn: () => p.start(profile?.id, instructions.trim() || undefined),
    onSuccess: () => {
      setInstructions("");
      setAsked(false);
      void qc.invalidateQueries({ queryKey: sgKeys.runs(p.code) });
    },
  });

  if (!p.model && profiles.isPending) return <p className="ait-jobs-note">Checking the AI set-up…</p>;
  if (!p.model && !profile)
    return (
      <p className="ait-jobs-note">
        {p.needs} needs an AI service: <Link to="/settings?section=ai-providers">Settings → AI models</Link>.
      </p>
    );
  return (
    <div className="sg-find-job">
      {!asked ? (
        <Button disabled={active} onClick={() => setAsked(true)}>
          {p.button}
        </Button>
      ) : (
        <>
          <p className="ait-jobs-note">
            {p.explain}{" "}
            {p.model?.built_in ? <>The text <strong>stays on this computer</strong>: the app's built-in AI reads it.</>
              : p.model ? <>The text goes to a <strong>{destinationWords("local_ai")}</strong> model ({p.model.name}).</>
                : profile && <>The text goes to a <strong>{destinationWords(profile.destination)}</strong> model ({profile.name}); privileged and
                  sealed material is left out.</>}
          </p>
          {profile && usable.length > 1 && (
            <Select
              aria-label="AI service"
              value={profile.id}
              onChange={setProfileId}
              options={usable.map((x) => ({ value: x.id, label: x.name }))}
              popupMatchSelectWidth={false}
            />
          )}
          {!p.model && <Input.TextArea
            aria-label="Anything to look out for (optional)"
            placeholder="Anything to look out for (optional)"
            autoSize={{ minRows: 1, maxRows: 4 }}
            maxLength={2000}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
          />}
          <div className="sg-find-row">
            <Button type="primary" loading={start.isPending} onClick={() => start.mutate()}>
              Start
            </Button>
            <Button type="text" onClick={() => setAsked(false)}>
              Cancel
            </Button>
          </div>
        </>
      )}
      {start.isError && (
        <p className="sg-error" role="alert">
          {errorText(start.error, "AI run")}
        </p>
      )}
      {latest && (
        <p className="ait-jobs-note" role="status">
          Last time: {jobRunLine(latest, p.noun, p.busy)}
          {latest.status === "done" && latest.created_count > 0 && (
            <>
              {" "}
              · <Link to={inboxKindUrl(p.code, p.inboxKind)}>Review in the Inbox</Link>
            </>
          )}
        </p>
      )}
      {latest && !active && (
        <LeftOutAll code={p.code} places={latest.scope.left_out} records={latest.scope.left_out_text} some={latest.scope.some_left_out}
          to={p.kind === "draft_edits" ? { url: draftUrl(p.code, p.id), label: "Open the draft" }
            : p.kind === "proof_check" ? { url: claimUrl(p.code, p.id), label: `Open allegation ${p.id}` } : undefined} />
      )}
    </div>
  );
}

/** AI view job on an allegation: AI checks its recorded proof and flags what looks weak, as Inbox suggestions. */
export function ProofCheckJob({ code, claim }: { code: string; claim: string }) {
  return (
    <ProposalJob
      code={code}
      kind="proof_check"
      id={claim}
      start={(profileId, instructions) =>
        api<SuggestionRun>(`proceedings/${encodeURIComponent(code)}/analysis/proof-check`, {
          method: "POST",
          body: JSON.stringify({ claim, profile_id: profileId, instructions }),
        })
      }
      button={`Check the proof of allegation ${claim}…`}
      explain={
        <>
          AI reads allegation {claim}: its elements, facts, positions and linked evidence, and points out where the
          proof looks weak, with what would help. Accepting one adds a follow-up task.
        </>
      }
      noun={["concern", "concerns"]}
      inboxKind="Weak proof to look at"
      needs="Checking the proof"
      busy="Checking…"
    />
  );
}
