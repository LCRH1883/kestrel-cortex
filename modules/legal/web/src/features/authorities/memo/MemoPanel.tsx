import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Checkbox, Input, Radio } from "antd";
import { useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, draftUrl } from "@caseorg/ui/links/urls";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { AiModelSelector } from "@caseorg/core-web/features/ai/AiModelSelector";
import type { AiProfile, ReasoningEffort } from "@caseorg/core-web/features/ai/types";
import type { LegalBrief } from "../../claims/legalApi";
import {
  destinationLabel,
  isActive,
  memoApi,
  memoErrorText,
  memoKeys,
  STATUS,
  type MemoLength,
  type MemoRun,
} from "./api";
import "./memo.css";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const LENGTHS: { value: MemoLength; label: string }[] = [
  { value: "short", label: "Short" },
  { value: "standard", label: "Standard" },
  { value: "long", label: "Long" },
];

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const when = (iso: string | null) => formatDateTime(iso);

/**
 * Right-panel form: ask an AI profile to draft a research memo for one allegation from the
 * authorities, sections and arguments already in the case file, then follow its runs.
 */
export function MemoPanel({ code, localId, onClose }: { code: string; localId: string; onClose: () => void }) {
  return (
    <div className="mm-panel">
      <div className="mm-head">
        <span className="mm-ai" aria-label="AI-written">
          AI
        </span>
        <span className="mm-title">
          Draft research memo for <span className="mono">{localId}</span>
        </span>
        <Button size="small" type="text" onClick={onClose}>
          Close
        </Button>
      </div>
      <MemoForm code={code} localId={localId} />
      <MemoRuns code={code} localId={localId} />
    </div>
  );
}

function MemoForm({ code, localId }: { code: string; localId: string }) {
  const qc = useQueryClient();
  const ids = { profile: useId(), length: useId(), instr: useId() };
  const profiles = useQuery({ queryKey: ["ai-profiles"], queryFn: () => api<AiProfile[]>("ai/profiles") });
  // Same query as the worksheet (ClaimWorksheet.briefQuery), so this reads its cache.
  const brief = useQuery({
    queryKey: ["brief", code, localId],
    queryFn: () => api<LegalBrief>(`proceedings/${code}/claims/${localId}/brief`),
  });
  const enabled = (profiles.data ?? []).filter((p) => p.enabled);
  const [profileId, setProfileId] = useState<number | undefined>();
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("");
  const [fastMode, setFastMode] = useState(false);
  const profile = enabled.find((p) => p.id === profileId) ?? enabled.find((p) => p.is_default) ?? enabled[0];
  const [includeOpposing, setIncludeOpposing] = useState(true);
  const [length, setLength] = useState<MemoLength>("standard");
  const [instructions, setInstructions] = useState("");
  /** The server's reason when it refused to start (400): Start stays off until "Check again". */
  const [blocked, setBlocked] = useState<string | null>(null);

  const seen = useMemo(() => {
    const b = brief.data;
    if (!b) return null;
    const uses = b.authorities.filter((u) => includeOpposing || u.argument?.side !== "opposing");
    return {
      ours: b.arguments.filter((a) => a.side !== "opposing").length,
      opposing: b.arguments.filter((a) => a.side === "opposing").length,
      authorities: new Set(uses.map((u) => u.authority.id)).size,
      pinpoints: new Set(uses.map((u) => u.pinpoint.id)).size,
    };
  }, [brief.data, includeOpposing]);

  const start = useMutation({
    mutationFn: () =>
      memoApi.start(code, localId, {
        profile_id: profile?.id,
        model_id: modelId.trim() || undefined,
        reasoning_effort: reasoningEffort || undefined,
        fast_mode: fastMode || undefined,
        include_opposing: includeOpposing,
        length,
        instructions: instructions.trim(),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: memoKeys.runs(code, localId) }),
    onError: (e) => {
      if (e instanceof ApiError && e.status === 400) setBlocked(e.message);
    },
  });

  if (profiles.isPending) return <p className="mm-note mm-pad">Checking AI profiles…</p>;
  if (profiles.isError || enabled.length === 0) {
    return (
      <div className="mm-pad" role="note">
        <p className="mm-note">
          <span className="dot m-pending" aria-hidden /> No AI profile is enabled, so the AI cannot draft a memo.
          {profiles.isError && <> (The AI profiles could not be loaded: {profiles.error.message})</>}
        </p>
        <p className="mm-note">
          An administrator can add and enable a profile under <Link to="/settings?section=ai-providers">Settings → AI models</Link>.
          You can still write the memo yourself in <Link to={`/c/${encodeURIComponent(code)}/drafts`}>Drafts</Link>.
        </p>
        <Button size="small" disabled>
          Start
        </Button>
      </div>
    );
  }

  const hosted = profile?.destination === "hosted_ai";
  const startError = start.isError && !(start.error instanceof ApiError && start.error.status === 400);

  return (
    <form
      className="mm-form mm-pad"
      onSubmit={(e) => {
        e.preventDefault();
        if (!blocked) start.mutate();
      }}
    >
      <div className="mm-field">
        <span id={ids.profile}>AI &amp; model</span>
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
      <p className="mm-note">
        {hosted ? (
          <>
            <span className="dot m-warn" aria-hidden /> <strong>Hosted</strong>: sent to a provider outside this computer.
            Hosted profiles don't receive withheld quotes: pinpoint quotes your sharing rules keep from hosted providers are
            left out, and those sources are listed without quotes.
          </>
        ) : (
          <>
            <span className="dot m-ok" aria-hidden /> <strong>Local</strong>: stays on this computer or network.
          </>
        )}
      </p>

      <Checkbox checked={includeOpposing} onChange={(e) => setIncludeOpposing(e.target.checked)}>
        Include opposing arguments and their authorities
      </Checkbox>

      <div className="mm-field">
        <span id={ids.length}>Length</span>
        <Radio.Group
          aria-labelledby={ids.length}
          value={length}
          onChange={(e) => setLength(e.target.value as MemoLength)}
          options={LENGTHS}
        />
      </div>

      <label className="mm-field">
        <span id={ids.instr}>Instructions (optional)</span>
        <Input.TextArea
          aria-labelledby={ids.instr}
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          maxLength={1000}
          showCount
          autoSize={{ minRows: 2, maxRows: 6 }}
          placeholder="Research focus and jurisdictions to compare"
        />
      </label>

      <section className="mm-seen" aria-label="What the AI will see">
        <div className="mm-sub">What the AI will see</div>
        {seen ? (
          <ul>
            <li>
              The allegation and its legal elements; {plural(seen.ours, "argument")} for our side
              {includeOpposing ? `, ${plural(seen.opposing, "opposing argument")}` : " (opposing arguments left out)"}.
            </li>
            <li>
              {plural(seen.pinpoints, "pinpoint")} in {plural(seen.authorities, "authority", "authorities")}, with
              propositions, roles and verified flags; quotes only where your sharing rules allow.
            </li>
            <li>Pinned legislation sections, including flags for changes, missing text or repeal, and treatment summaries.</li>
            <li>
              <strong>Your notes are never sent</strong>: authority, section and case notes, review notes and evidence text
              stay here.
            </li>
          </ul>
        ) : brief.isError ? (
          <p className="mm-note">The allegation could not be loaded: {brief.error.message}</p>
        ) : (
          <p className="mm-note">Counting…</p>
        )}
      </section>

      {blocked && (
        <p className="mm-note mm-blocked" role="alert">
          <span className="dot m-warn" aria-hidden /> Can't start: {blocked}{" "}
          <Link to={`/c/${encodeURIComponent(code)}/claims/${encodeURIComponent(localId)}?tab=authorities`}>
            Authorities tab
          </Link>{" "}
          ·{" "}
          <button type="button" className="cl-act" onClick={() => (setBlocked(null), start.reset())}>
            Check again
          </button>
        </p>
      )}
      {startError && (
        <p className="mm-note mm-error" role="alert">
          <span className="dot m-err" aria-hidden /> {memoErrorText(start.error, localId)}
        </p>
      )}

      <div className="mm-actions">
        <Button size="small" type="primary" htmlType="submit" loading={start.isPending} disabled={!!blocked || !profile}>
          Start
        </Button>
        <span className="mm-note">The result is a new draft marked “AI draft”. Check every statement and citation.</span>
      </div>
    </form>
  );
}

function MemoRuns({ code, localId }: { code: string; localId: string }) {
  const qc = useQueryClient();
  const runs = useQuery({
    queryKey: memoKeys.runs(code, localId),
    queryFn: () => memoApi.runs(code, localId),
    refetchInterval: (q) => (q.state.data?.some((r) => isActive(r.status)) ? 2000 : false),
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
  const cancel = useMutation({
    mutationFn: (id: number) => memoApi.cancel(code, id),
    onSettled: () => qc.invalidateQueries({ queryKey: memoKeys.runs(code, localId) }),
  });

  return (
    <section className="mm-runs" aria-label={`Memo runs for ${localId}`}>
      <div className="mm-sub mm-pad-x">
        Runs{runs.data ? <span className="num"> {runs.data.length}</span> : null}
      </div>
      {runs.isPending ? (
        <p className="mm-note mm-pad">Loading runs…</p>
      ) : runs.isError ? (
        <p className="mm-note mm-pad mm-error" role="alert">
          <span className="dot m-err" aria-hidden /> Could not load the runs: {memoErrorText(runs.error, localId)}
        </p>
      ) : runs.data.length === 0 ? (
        <p className="mm-note mm-pad">No memo drafted for {localId} yet.</p>
      ) : (
        <ul className="mm-list">
          {runs.data.map((r) => (
            <RunRow
              key={r.id}
              code={code}
              run={r}
              cancelling={cancel.isPending && cancel.variables === r.id}
              onCancel={() => cancel.mutate(r.id)}
            />
          ))}
        </ul>
      )}
      {cancel.isError && (
        <p className="mm-note mm-pad mm-error" role="alert">
          <span className="dot m-err" aria-hidden /> Could not cancel: {memoErrorText(cancel.error, localId)}
        </p>
      )}
    </section>
  );
}

function RunRow({
  code,
  run,
  cancelling,
  onCancel,
}: {
  code: string;
  run: MemoRun;
  cancelling: boolean;
  onCancel: () => void;
}) {
  const s = STATUS[run.status] ?? { label: run.status, mark: "m-pending" };
  const c = run.source_counts ?? {};
  const counts = [
    c.authorities != null && plural(c.authorities, "authority", "authorities"),
    c.pinpoints != null && plural(c.pinpoints, "pinpoint"),
    c.sections != null && plural(c.sections, "section"),
  ].filter(Boolean);
  const doc = run.document;

  return (
    <li className="mm-run">
      <div className="mm-run-line">
        <span className="mm-status">
          <span className={`dot ${s.mark}`} aria-hidden />
          {s.label}
        </span>
        <span className="mm-meta">
          #{run.id} · {when(run.created_at)}
          {run.profile && (
            <>
              {" "}
              · {run.profile.name} ({destinationLabel(run.profile.destination)})
            </>
          )}
        </span>
        {isActive(run.status) && (
          <Button size="small" onClick={onCancel} loading={cancelling} className="mm-cancel">
            Cancel
          </Button>
        )}
      </div>
      {(counts.length > 0 || (c.withheld_quotes ?? 0) > 0) && (
        <div className="mm-meta">
          Sent {counts.join(" · ") || "no sources"}
          {(c.withheld_quotes ?? 0) > 0 && (
            <>
              {" "}
              · <span className="dot m-privileged" aria-hidden /> {plural(c.withheld_quotes!, "quote")} withheld from the
              hosted provider
            </>
          )}
        </div>
      )}
      {run.status === "failed" && (
        <div className="mm-error" role="alert">
          <span className="dot m-err" aria-hidden /> {run.error || "The AI run failed without a message."}
        </div>
      )}
      {!isActive(run.status) && (
        <LeftOutAll code={code} places={run.left_out} records={run.left_out_text} some={run.some_left_out}
          to={{ url: claimUrl(code, run.claim.local_id), label: `Open allegation ${run.claim.local_id}` }} />
      )}
      {run.problems.length > 0 && (
        <details className="mm-problems">
          <summary>
            <span className="dot m-warn" aria-hidden /> {plural(run.problems.length, "problem")} found in the AI output
          </summary>
          <ul>
            {run.problems.map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        </details>
      )}
      {doc && (
        <div className="mm-open">
          <span className="mm-ai" aria-label="AI-written">
            AI
          </span>
          <RefLink to={doc.url || draftUrl(code, doc.id)} title="Open the AI-drafted memo">
            Open memo
          </RefLink>
          <span className="mm-meta">{doc.title}</span>
        </div>
      )}
      {run.finished_at && <div className="mm-meta">Finished {when(run.finished_at)}</div>}
    </li>
  );
}
