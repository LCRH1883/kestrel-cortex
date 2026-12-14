import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Segmented, Select } from "antd";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { AiModelSelector } from "@caseorg/core-web/features/ai/AiModelSelector";
import type { AiProfile, ReasoningEffort } from "@caseorg/core-web/features/ai/types";
import { destinationWords, errorText, pickerApi, RUN_STATUS_LABEL, sgApi, sgKeys, type RunScopeKind } from "./api";
import type { RuleRunResult, SuggestionRun } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const RUN_DOT: Record<SuggestionRun["status"], string> = {
  queued: "m-pending",
  running: "m-running",
  done: "m-ok",
  failed: "m-err",
};

/** Left panel "Find suggestions": deterministic rules, Ask AI (an enabled AI profile) and recent AI runs. */
export function FindPanel({ code, ready }: { code: string; ready: boolean }) {
  return (
    <>
      <PanelSection title="Find suggestions">
        <RulesBlock code={code} />
        <AskAiBlock code={code} ready={ready} />
      </PanelSection>
      <RunsSection code={code} ready={ready} />
    </>
  );
}

function RulesBlock({ code }: { code: string }) {
  const qc = useQueryClient();
  const [result, setResult] = useState<RuleRunResult | null>(null);
  const run = useMutation({
    mutationFn: () => sgApi.runRules(code),
    onSuccess: (r) => {
      setResult(r);
      qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    },
  });
  return (
    <div className="an-pad sg-block">
      <div className="sg-sub">Rules</div>
      <p className="an-note">
        Checks the recorded analysis for patterns (a passage shared by two events, possible common origins, undated
        events with date wording). Running again does not repeat suggestions.
      </p>
      <Button size="small" loading={run.isPending} onClick={() => run.mutate()}>
        Run rules
      </Button>
      {run.isError && (
        <p className="sg-error" role="alert">
          {errorText(run.error, "rules")}
        </p>
      )}
      <div role="status">
        {result && (
          <ul className="sg-rule-result" aria-label="Rule results">
            {result.rules.map((r) => (
              <li key={r.name}>
                <span>{r.label}</span>
                <span className="cl-meta">
                  <span className="num">{r.created}</span> new · <span className="num">{r.existing}</span> already listed
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function AskAiBlock({ code, ready }: { code: string; ready: boolean }) {
  const qc = useQueryClient();
  const ids = { scope: useId(), instr: useId() };
  const profiles = useQuery({ queryKey: ["ai-profiles"], queryFn: () => api<AiProfile[]>("ai/profiles") });
  const enabled = (profiles.data ?? []).filter((p) => p.enabled);
  const [profileId, setProfileId] = useState<number | undefined>();
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("");
  const [fastMode, setFastMode] = useState(false);
  const profile = enabled.find((p) => p.id === profileId) ?? enabled.find((p) => p.is_default) ?? enabled[0];
  const [scopeKind, setScopeKind] = useState<RunScopeKind>("claim");
  const [scopeId, setScopeId] = useState<string | undefined>();
  const [instructions, setInstructions] = useState("");
  const noAi = profiles.isSuccess && enabled.length === 0;

  const options = useQuery({
    queryKey: sgKeys.pickers(code, scopeKind === "claim" ? "claims" : scopeKind === "incident" ? "incidents" : "events"),
    queryFn: () =>
      scopeKind === "claim" ? pickerApi.claims(code) : scopeKind === "incident" ? pickerApi.incidents(code) : pickerApi.events(code),
    enabled: ready && !noAi,
  });

  const start = useMutation({
    mutationFn: () =>
      sgApi.startRun(code, {
        profile_id: profile?.id,
        model_id: modelId.trim() || undefined,
        reasoning_effort: reasoningEffort || undefined,
        fast_mode: fastMode || undefined,
        scope: { kind: scopeKind, id: scopeKind === "event" ? Number(scopeId) : scopeId! },
        instructions: instructions.trim() || undefined,
      }),
    onSuccess: () => {
      setInstructions("");
      qc.invalidateQueries({ queryKey: sgKeys.runs(code) });
    },
  });

  return (
    <div className="an-pad sg-block" aria-labelledby={ids.scope}>
      <div className="sg-sub">Ask AI</div>
      {profiles.isPending ? (
        <p className="an-none">Checking AI profiles…</p>
      ) : noAi || profiles.isError ? (
        <div className="sg-disabled" role="note">
          <p className="an-note">
            <span className="dot m-pending" aria-hidden /> Ask AI is off: no AI profile is enabled. Everything else on this
            page — rules, review and search terms — works without AI.
          </p>
          <p className="an-note">
            An administrator can add and enable a profile under <Link to={`/c/${encodeURIComponent(code)}/ai`}>AI</Link>.
          </p>
          <Button size="small" disabled>
            Ask AI
          </Button>
        </div>
      ) : (
        <div className="sg-ask">
          <div className="sg-field">
            <span>AI &amp; model</span>
            <AiModelSelector
              mode="profile"
              size="small"
              profiles={profiles.data}
              value={{
                profileId: profile?.id ?? null,
                modelId,
                reasoningEffort,
                fastMode,
              }}
              onChange={(next) => {
                setProfileId(next.profileId ?? undefined);
                setModelId(next.modelId);
                setReasoningEffort(next.reasoningEffort);
                setFastMode(Boolean(next.fastMode));
              }}
            />
          </div>
          {profile && (
            <p className="an-note">
              Sends excerpts to a <strong>{destinationWords(profile.destination)}</strong> model. Only material your
              sharing rules allow for that destination is sent; privileged or sealed material is left out.
            </p>
          )}
          <div className="sg-field">
            <span id={ids.scope}>Look at</span>
            <Segmented
              size="small"
              aria-labelledby={ids.scope}
              value={scopeKind}
              onChange={(v) => {
                setScopeKind(v as RunScopeKind);
                setScopeId(undefined);
              }}
              options={[
                { value: "claim", label: "Allegation" },
                { value: "incident", label: "Incident" },
                { value: "event", label: "Event" },
              ]}
            />
            <Select
              size="small"
              showSearch
              optionFilterProp="label"
              aria-label={`Choose ${scopeKind === "claim" ? "an allegation" : scopeKind === "incident" ? "an incident" : "an event"}`}
              placeholder={scopeKind === "claim" ? "Choose an allegation" : scopeKind === "incident" ? "Choose an incident" : "Choose an event"}
              loading={options.isPending}
              value={scopeId}
              onChange={(v: string) => setScopeId(v)}
              options={options.data ?? []}
              popupMatchSelectWidth
              style={{ width: "100%" }}
            />
          </div>
          <label className="sg-field">
            <span id={ids.instr}>Instructions (optional)</span>
            <Input.TextArea
              rows={2}
              aria-labelledby={ids.instr}
              value={instructions}
              maxLength={2000}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Describe what to look for"
            />
          </label>
          <div className="an-actions">
            <Button size="small" type="primary" disabled={!scopeId} loading={start.isPending} onClick={() => start.mutate()}>
              Ask AI
            </Button>
          </div>
          <p className="an-note">The AI only proposes. Each suggestion waits here for your review.</p>
          {start.isError && (
            <p className="sg-error" role="alert">
              {start.error instanceof ApiError && start.error.status === 400 ? start.error.message : errorText(start.error, "AI run")}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function RunsSection({ code, ready }: { code: string; ready: boolean }) {
  const qc = useQueryClient();
  const runs = useQuery({
    queryKey: sgKeys.runs(code),
    queryFn: () => sgApi.runs(code),
    enabled: ready,
    retry: false,
    // Poll while a run is in progress, then refresh the queue once.
    refetchInterval: (q) => {
      const active = (q.state.data ?? []).some((r) => r.status === "queued" || r.status === "running");
      return active ? 3000 : false;
    },
  });
  const list = runs.data ?? [];
  const active = list.some((r) => r.status === "queued" || r.status === "running");
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) qc.invalidateQueries({ queryKey: sgKeys.all(code) });
    wasActive.current = active;
  }, [active, code, qc]);
  return (
    <PanelSection title="Recent AI runs" count={list.length} defaultOpen={list.length > 0}>
      {runs.isError ? (
        <p className="an-pad sg-error">{errorText(runs.error, "AI runs")}</p>
      ) : list.length === 0 ? (
        <p className="an-pad an-none">No AI runs yet.</p>
      ) : (
        <ul className="sg-runs">
          {list.slice(0, 20).map((r) => (
            <li key={r.run_id}>
              <div>
                <span className={`dot ${RUN_DOT[r.status]}`} aria-hidden /> <strong>{RUN_STATUS_LABEL[r.status]}</strong>
                <span className="cl-meta">
                  {" "}
                  · {r.scope.kind} {String(r.scope.id)} · <span className="num">{r.created_count}</span>{" "}
                  {r.created_count === 1 ? "suggestion" : "suggestions"}
                </span>
              </div>
              <div className="cl-meta">
                {r.profile ? `${r.profile.name} (${destinationWords(r.profile.destination).split(" ")[0]})` : "No profile"} ·{" "}
                {formatDateTime(r.created_at)}
              </div>
              {r.error && <div className="sg-error">{r.error}</div>}
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
