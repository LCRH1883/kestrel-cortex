import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Radio, Select } from "antd";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { AiIcon } from "@caseorg/ui/icons";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { AiModelSelector } from "@caseorg/core-web/features/ai/AiModelSelector";
import type { AiProfile, ReasoningEffort } from "@caseorg/core-web/features/ai/types";
import { destinationWords, errorText, pickerApi, RUN_STATUS_LABEL, sgApi, sgKeys, type RunScopeKind } from "./api";
import type { RuleRunResult } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const RUN_TONE = { queued: "neutral", running: "info", done: "ok", failed: "bad" } as const;

/** The right panel's "Find": deterministic rules, Ask AI (an enabled AI profile) and recent AI runs. */
export function FindPanel({ code, ready }: { code: string; ready: boolean }) {
  return (
    <>
      <PanelSection title="Rules">
        <RulesBlock code={code} />
      </PanelSection>
      <PanelSection title="Ask AI">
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
    <div className="sg-ask">
      <p className="sg-quiet">
        Checks the recorded analysis for patterns (a passage shared by two events, possible common origins, undated
        events with date wording). Running again does not repeat suggestions.
      </p>
      <Button loading={run.isPending} onClick={() => run.mutate()}>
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
                <span className="sg-quiet">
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
    <div className="sg-ask" aria-labelledby={ids.scope}>
      {profiles.isPending ? (
        <p className="sg-quiet">Checking AI profiles…</p>
      ) : noAi || profiles.isError ? (
        <div className="sg-disabled" role="note">
          <p className="sg-quiet">
            Ask AI is off: no AI profile is enabled. Everything else on this
            page — rules, review and search terms — works without AI.
          </p>
          <p className="sg-quiet">
            An administrator can add and enable a profile under <Link to="/settings?section=ai-providers">Settings → AI models</Link>.
          </p>
          <Button disabled>
            Ask AI
          </Button>
        </div>
      ) : (
        <div className="sg-ask">
          <div className="sg-field">
            <span>AI &amp; model</span>
            <AiModelSelector
              mode="profile"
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
            <p className="sg-quiet">
              Sends excerpts to a <strong>{destinationWords(profile.destination)}</strong> model. Only material your
              sharing rules allow for that destination is sent; privileged or sealed material is left out.
            </p>
          )}
          <div className="sg-field">
            <span id={ids.scope}>Look at</span>
            <Radio.Group
              aria-labelledby={ids.scope}
              value={scopeKind}
              onChange={({ target: { value: v } }) => {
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
              showSearch
              optionFilterProp="label"
              aria-label={`Choose ${scopeKind === "claim" ? "an allegation" : scopeKind === "incident" ? "an incident" : "an event"}`}
              placeholder={scopeKind === "claim" ? "Choose an allegation" : scopeKind === "incident" ? "Choose an incident" : "Choose an event"}
              loading={options.isPending}
              value={scopeId}
              onChange={(v: string) => setScopeId(v)}
              options={options.data ?? []}
              popupMatchSelectWidth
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
          <div className="sg-find-row">
            <Button type="primary" icon={<AiIcon aria-hidden />} disabled={!scopeId} loading={start.isPending} onClick={() => start.mutate()}>
              Ask AI
            </Button>
          </div>
          <p className="sg-quiet">The AI only proposes. Each suggestion waits here for your review.</p>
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
        <p className="sg-error">{errorText(runs.error, "AI runs")}</p>
      ) : list.length === 0 ? (
        <p className="sg-quiet">No AI runs yet.</p>
      ) : (
        <ul className="sg-runs">
          {list.slice(0, 20).map((r) => (
            <li key={r.run_id}>
              <div>
                <StatusChip tone={RUN_TONE[r.status]}>{RUN_STATUS_LABEL[r.status]}</StatusChip>
                <span className="sg-quiet">
                  {" "}
                  · {r.scope.kind} {String(r.scope.id)} · <span className="num">{r.created_count}</span>{" "}
                  {r.created_count === 1 ? "suggestion" : "suggestions"}
                </span>
              </div>
              <div className="sg-quiet">
                {r.profile ? `${r.profile.name} (${destinationWords(r.profile.destination).split(" ")[0]})` : "No profile"} ·{" "}
                {formatDateTime(r.created_at)}
              </div>
              {r.error && <div className="sg-error">{r.error}</div>}
              <LeftOutAll code={code} places={r.scope.left_out} records={r.scope.left_out_text} some={r.scope.some_left_out} />
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
