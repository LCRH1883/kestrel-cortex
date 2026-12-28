import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { useAiHere } from "@caseorg/core-web/features/ai/aiHere";
import { Link } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import type { AiProfile } from "@caseorg/core-web/features/ai/types";
import { destinationWords, errorText, sgApi, sgKeys, type RunScopeKind } from "./api";
import { latestRunFor, runLine } from "./findJobWords";
import type { RuleRunResult } from "./types";
import "./suggestions.css";

const inboxUrl = (code: string) => `/c/${encodeURIComponent(code)}/suggestions`;

/**
 * AI view job: ask AI for links and facts about one allegation, incident or event. What it finds waits in Inbox →
 * AI suggestions. (The full form with model settings and every run stays on the old Find suggestions screen.)
 */
export function FindForScope({ code, kind, id, name }: { code: string; kind: RunScopeKind; id: string | number; name: string }) {
  const qc = useQueryClient();
  const profiles = useQuery({ queryKey: ["ai-profiles"], queryFn: () => api<AiProfile[]>("ai/profiles"), staleTime: 60_000 });
  const usable = (profiles.data ?? []).filter((p) => p.enabled);
  const [profileId, setProfileId] = useState<number>();
  const profile = usable.find((p) => p.id === profileId) ?? usable.find((p) => p.is_default) ?? usable[0];
  const [instructions, setInstructions] = useState("");
  const [asked, setAsked] = useState(false);

  const runs = useQuery({
    queryKey: sgKeys.runs(code),
    queryFn: () => sgApi.runs(code),
    retry: false,
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => r.status === "queued" || r.status === "running") ? 3000 : false),
  });
  const latest = latestRunFor(runs.data ?? [], { kind, id });
  const active = latest?.status === "queued" || latest?.status === "running";
  // When a run ends, the Inbox list and counts change.
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) void qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    wasActive.current = active;
  }, [active, code, qc]);

  const start = useMutation({
    mutationFn: () =>
      sgApi.startRun(code, { profile_id: profile?.id, scope: { kind, id }, instructions: instructions.trim() || undefined }),
    onSuccess: () => {
      setInstructions("");
      setAsked(false);
      void qc.invalidateQueries({ queryKey: sgKeys.runs(code) });
    },
  });

  if (profiles.isPending) return <p className="ait-jobs-note">Checking the AI set-up…</p>;
  if (!profile)
    return (
      <p className="ait-jobs-note">
        Finding links and facts needs an AI service: <Link to="/settings?section=ai-providers">Settings → AI models</Link>.
      </p>
    );
  return (
    <div className="sg-find-job">
      {!asked ? (
        <Button disabled={active} onClick={() => setAsked(true)}>
          Find links and facts for {name}…
        </Button>
      ) : (
        <>
          <p className="ait-jobs-note">
            AI looks at {name} and suggests links and facts. Excerpts go to a <strong>{destinationWords(profile.destination)}</strong>{" "}
            model ({profile.name}); privileged and sealed material is left out.
          </p>
          {usable.length > 1 && (
            <Select
              aria-label="AI service"
              value={profile.id}
              onChange={setProfileId}
              options={usable.map((p) => ({ value: p.id, label: p.name }))}
              popupMatchSelectWidth={false}
            />
          )}
          <Input.TextArea
            aria-label="What to look for (optional)"
            placeholder="What to look for (optional)"
            autoSize={{ minRows: 1, maxRows: 4 }}
            maxLength={2000}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
          />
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
          {start.error instanceof ApiError && start.error.status === 400 ? start.error.message : errorText(start.error, "AI run")}
        </p>
      )}
      {latest && (
        <p className="ait-jobs-note" role="status">
          Last time: {runLine(latest)}
          {latest.status === "done" && latest.created_count > 0 && (
            <>
              {" "}
              · <Link to={`${inboxUrl(code)}?from=analysis`}>Review in the Inbox</Link>
            </>
          )}
        </p>
      )}
      {latest && !active && <LeftOutAll code={code} places={latest.scope.left_out} records={latest.scope.left_out_text} some={latest.scope.some_left_out} />}
    </div>
  );
}

/** AI view job (no AI): check the recorded chronology for patterns; new suggestions wait in the Inbox. */
export function RunRulesJob({ code }: { code: string }) {
  const qc = useQueryClient();
  const [result, setResult] = useState<RuleRunResult | null>(null);
  const run = useMutation({
    mutationFn: () => sgApi.runRules(code),
    onSuccess: (r) => {
      setResult(r);
      void qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    },
  });
  const made = result?.rules.reduce((n, r) => n + r.created, 0) ?? 0;
  return (
    <div className="sg-find-job">
      <Button
        loading={run.isPending}
        onClick={() => run.mutate()}
        title="A passage shared by two events, possible common origins, undated events with date wording"
      >
        Check for patterns
      </Button>
      {run.isError && (
        <p className="sg-error" role="alert">
          {errorText(run.error, "rules")}
        </p>
      )}
      {result && (
        <p className="ait-jobs-note" role="status">
          {made === 0 ? "Nothing new found." : `${made} new ${made === 1 ? "suggestion" : "suggestions"}.`}{" "}
          {made > 0 && <Link to={`${inboxUrl(code)}?from=analysis`}>Review in the Inbox</Link>}
        </p>
      )}
    </div>
  );
}

/**
 * Offer the chronology's AI jobs in the AI view: links and facts for the open incident and/or event, and the
 * pattern check for the whole chronology.
 */
export function useChronologyAiJobs(code: string, open: { incident?: string; event?: number }) {
  useAiHere(
    {
      jobsTitle: open.event ? "For this event" : open.incident ? `For incident ${open.incident}` : "For the chronology",
      jobs: (
        <>
          {open.event && <FindForScope code={code} kind="event" id={open.event} name="this event" />}
          {open.incident && <FindForScope code={code} kind="incident" id={open.incident} name={`incident ${open.incident}`} />}
          <RunRulesJob code={code} />
          <p className="ait-jobs-note">What is found waits in Inbox → AI suggestions. Nothing changes until you accept it.</p>
        </>
      ),
    },
    [code, open.incident, open.event],
  );
}
