import { DeleteOutlined, EditOutlined, FileSearchOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button, Popconfirm } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { Dot, TextAction } from "../../claims/ui";
import { AddGroupForm, AddPremiseForm, AuthorityLinkForm, CiteSourceForm, PremiseNoteForm, ReviewControl, UseAsPremiseForm } from "./forms/StepForms";
import { ChallengeForm, type ChallengePrefill } from "./forms/ChallengeForm";
import { directionWord, WriteError } from "./forms/common";
import { EditInferenceForm, InferenceForm, type InferencePrefill } from "./forms/InferenceForm";
import {
  CHALLENGE_KINDS,
  challengeKey,
  challengeKindLabel,
  groupKindLabel,
  GROUP_KIND_OPTIONS,
  inferenceKey,
  proofApi,
  REVIEW_TEXT,
  shorten,
  useAfterWrite,
  usePickerData,
  type PickerData,
} from "./mutations";
import type { InferencePayload, ProofEdge, ProofFlag, ProofInspectorProps, ProofNode, ProofNodeKind, ProofResponse } from "./types";
import "../analysis.css";
import "./forms.css";

// ---------------------------------------------------------------- words

const KIND_WORD: Record<ProofNodeKind, string> = {
  use: "Evidence use",
  anchor: "Source passage",
  prop: "Factual proposition",
  inference: "Reasoning step",
  element: "Legal element",
  claim: "Allegation",
  argument: "Argument",
  challenge: "Challenge",
  pin: "Authority pinpoint",
};

const SIDE_WORD: Record<string, string> = { ours: "Ours", opposing: "Opposing", neutral: "Neutral" };

/** Short name for sentences: the local id when there is one ("P2", "I1"), else the label. */
function nameOf(n: ProofNode | undefined, fallback: string): string {
  if (!n) return fallback;
  if (n.record.local_id && (n.kind === "prop" || n.kind === "inference" || n.kind === "claim")) return n.record.local_id;
  return `“${shorten(n.label, 60)}”`;
}

/** Node-style reference for forms: "prop:12", "use:30", "inference:4", "element:3", "claim:1", "argument:2". */
const refOf = (n: ProofNode) => `${n.kind}:${n.record.id}`;

type Mode =
  | { kind: "view" }
  | { kind: "connect"; source: string; target: string }
  | { kind: "new-step"; prefill?: InferencePrefill; intro?: string }
  | { kind: "edit-step"; step: string }
  | { kind: "add-group"; step: string }
  | { kind: "add-premise"; step: string; groupId?: number; fixed?: string; intro?: string }
  | { kind: "premise-note"; step: string; premise: { id: number; note: string } }
  | { kind: "use-as-premise"; premise: string }
  | { kind: "challenge"; step: string; prefill?: ChallengePrefill; intro?: string }
  | { kind: "cite"; owner: { inference: string } | { challenge: number } }
  | { kind: "authority"; step: string };

type SetMode = (m: Mode) => void;

interface Ctx {
  code: string;
  proof: ProofResponse | undefined;
  nodes: Map<string, ProofNode>;
  data: PickerData;
  setMode: SetMode;
  onSelect: (id: string | null) => void;
  onOpenSource: ProofInspectorProps["onOpenSource"];
  afterWrite: (gone?: readonly unknown[]) => void;
}

// ---------------------------------------------------------------- inspector

/** Right panel "Details" for the proof map: the selection in words, its reasoning, and the forms that change it. */
export function ProofInspector({ code, proof, selected, onSelect, connectRequest, onConnectHandled, onOpenSource, onChanged }: ProofInspectorProps) {
  const [mode, setModeState] = useState<Mode>({ kind: "view" });
  // A form belongs to the selection it was opened on, except one opened from a drawn connection.
  const [owner, setOwner] = useState<string | null>(selected);
  const [sticky, setSticky] = useState(false);
  if (owner !== selected) {
    setOwner(selected);
    if (mode.kind !== "view" && !sticky) setModeState({ kind: "view" });
    setSticky(false);
  }
  const setMode: SetMode = (m) => {
    setSticky(false);
    setModeState(m);
  };

  useEffect(() => {
    if (!connectRequest) return;
    setModeState({ kind: "connect", source: connectRequest.source, target: connectRequest.target });
    setSticky(true);
    onConnectHandled();
  }, [connectRequest, onConnectHandled]);

  const claim = proof?.scope.claim?.local_id ?? (proof?.scope.kind === "claim" ? (proof.scope.local_id ?? undefined) : undefined);
  const data = usePickerData(code, claim);
  const afterWrite = useAfterWrite(code, onChanged);
  const nodes = new Map((proof?.nodes ?? []).map((n) => [n.id, n]));
  const edges = new Map((proof?.edges ?? []).map((e) => [e.id, e]));
  const ctx: Ctx = { code, proof, nodes, data, setMode, onSelect, onOpenSource, afterWrite };
  const back = () => setMode({ kind: "view" });

  if (mode.kind !== "view") return <div className="pfi-inspector"><ModeView ctx={ctx} mode={mode} back={back} /></div>;

  const node = selected ? nodes.get(selected) : undefined;
  const edge = selected && !node ? edges.get(selected) : undefined;
  return (
    <div className="pfi-inspector">
      {node ? <NodeView ctx={ctx} node={node} /> : edge ? <EdgeView ctx={ctx} edge={edge} /> : <Overview ctx={ctx} selected={selected} />}
    </div>
  );
}

// ---------------------------------------------------------------- nothing selected

function Overview({ ctx, selected }: { ctx: Ctx; selected: string | null }) {
  const flagged = (ctx.proof?.nodes ?? []).filter((n) => n.flags.length);
  return (
    <>
      <PanelSection title="What this map shows">
        <div className="an-pad">
          {selected && <p className="an-note">The selected record is not on this map any more.</p>}
          <p className="an-note">
            How reasoning connects sources and facts to the legal elements of {ctx.proof?.scope.label ?? "this allegation"}: who
            puts each step forward, which premises it needs together, what it cites, and how it is challenged. Nothing on the
            map is a court finding; a reasoning step or challenge is someone's position until the court decides.
          </p>
          <div className="an-actions">
            <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "new-step" })}>
              Add a reasoning step
            </TextAction>
          </div>
        </div>
      </PanelSection>
      <PanelSection title="Legend">
        <dl className="pfi-legend an-pad">
          <dt>Source boxes</dt>
          <dd>An evidence use or passage. “Supports”, “contradicts” or “qualifies” is written on its line.</dd>
          <dt>Proposition</dt>
          <dd>One factual assertion, with who asserts it.</dd>
          <dt>Reasoning step (I1, I2 …)</dt>
          <dd>A move from premises to one conclusion, put forward by a party or as your working step.</dd>
          <dt>Premise groups</dt>
          <dd>
            “Jointly required” — every premise in the group is needed. “Any one of” — one is enough. “Context” — background only.
            Every group that is not context is needed. The number of lines into a step is not a measure of anything.
          </dd>
          <dt>Element and allegation</dt>
          <dd>What must be established, and the claim it belongs to.</dd>
          <dt>Challenge</dt>
          <dd>Someone disputes a premise, the step itself, or its conclusion. Steps that rely on it are flagged for review.</dd>
          <dt>Authority pinpoint</dt>
          <dd>A paragraph of law linked to reasoning, with its role (supporting, adverse, limiting, distinguishing).</dd>
          <dt>Review state</dt>
          <dd>Written on each box: proposed, reviewed or rejected. Review means you checked it, not that it is proved.</dd>
        </dl>
      </PanelSection>
      {flagged.length > 0 && (
        <PanelSection title="Review prompts" count={flagged.length}>
          {flagged.map((n) => (
            <ListRow key={n.id} title={nameOf(n, n.id)} meta={KIND_WORD[n.kind]} onClick={() => ctx.onSelect(n.id)}
              secondary={n.flags.map((f) => f.text).join(" ")} />
          ))}
        </PanelSection>
      )}
    </>
  );
}

// ---------------------------------------------------------------- node

function RecordSection({ node, children }: { node: ProofNode; children?: ReactNode }) {
  return (
    <PanelSection title={KIND_WORD[node.kind]}>
      <div className="an-pad">
        <div className="an-title">
          {node.record.local_id && <span className="id">{node.record.local_id} · </span>}
          {node.label}
        </div>
        {node.sublabel && <div className="cl-meta">{node.sublabel}</div>}
        <PropertyList labelWidth={104}>
          {node.side && <Prop label="Side">{SIDE_WORD[node.side] ?? node.side}</Prop>}
          {node.proponent !== undefined && <Prop label="Put forward by">{node.proponent || "Working step (no party)"}</Prop>}
          {node.review_status && <Prop label="Review">{REVIEW_TEXT[node.review_status] ?? node.review_status}</Prop>}
          {node.dispute_state && <Prop label="Dispute">{node.dispute_state}</Prop>}
          {node.href && (
            <Prop label="Record">
              <Link to={node.href}>Open the record</Link>
            </Prop>
          )}
        </PropertyList>
        {children && <div className="an-actions">{children}</div>}
      </div>
    </PanelSection>
  );
}

function FlagList({ ctx, flags }: { ctx: Ctx; flags: (ProofFlag | string)[] }) {
  if (!flags.length) return null;
  return (
    <PanelSection title="Review prompts" count={flags.length}>
      <ul className="pfi-flags an-pad" aria-label="Review prompts">
        {flags.map((f, i) => {
          const flag = typeof f === "string" ? { text: f, refs: [] as string[], code: "" } : f;
          return (
            <li key={i} className="pfi-flag">
              <Dot kind="warn" label="Needs review" />
              <span>
                <span className="pfi-flag-text">{flag.text}</span>
                {flag.refs.length > 0 && (
                  <span className="pfi-flag-refs">
                    {flag.refs.map((r) => {
                      const n = ctx.nodes.get(r);
                      const e = n ? undefined : ctx.proof?.edges.find((x) => x.id === r);
                      if (!n && !e) return null;
                      return (
                        <TextAction key={r} onClick={() => ctx.onSelect(r)}>
                          {n ? nameOf(n, r) : `link ${nameOf(ctx.nodes.get(e!.source), e!.source)} → ${nameOf(ctx.nodes.get(e!.target), e!.target)}`}
                        </TextAction>
                      );
                    })}
                  </span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="an-pad an-note">A prompt says what to look at again. It does not decide that anything fails.</p>
    </PanelSection>
  );
}

/** Steps on the map that conclude on, or use as a premise, the given node. */
function RelatedSteps({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const edges = ctx.proof?.edges ?? [];
  const concluding = edges.filter((e) => e.kind === "CONCLUDES" && e.target === node.id).map((e) => e.source);
  const using = edges.filter((e) => e.kind === "PREMISE" && e.source === node.id);
  if (!concluding.length && !using.length) return null;
  return (
    <PanelSection title="Reasoning steps" count={concluding.length + using.length}>
      {concluding.map((id) => {
        const n = ctx.nodes.get(id);
        return <ListRow key={`c-${id}`} title={nameOf(n, id)} meta="concludes here" secondary={n?.label} onClick={() => ctx.onSelect(id)} />;
      })}
      {using.map((e) => {
        const n = ctx.nodes.get(e.target);
        return (
          <ListRow key={`p-${e.id}`} title={nameOf(n, e.target)}
            meta={`uses this as a premise${e.group ? ` (group ${e.group.label}, ${e.group.kind_label || groupKindLabel(e.group.kind)})` : ""}`}
            secondary={n?.label} onClick={() => ctx.onSelect(e.target)} />
        );
      })}
    </PanelSection>
  );
}

function NodeView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  if (node.kind === "inference") return <StepView ctx={ctx} node={node} />;
  if (node.kind === "challenge") return <ChallengeView ctx={ctx} node={node} />;
  const canConclude = node.kind === "prop" || node.kind === "element" || node.kind === "claim";
  const canPremise = node.kind === "prop" || node.kind === "use";
  const role = node.kind === "pin" ? pinRole(ctx, node) : null;
  return (
    <>
      <RecordSection node={node}>
        {node.source && (node.kind === "use" || node.kind === "anchor") && (
          <TextAction icon={<FileSearchOutlined />} onClick={() => ctx.onOpenSource(node.source!)}>
            Open source
          </TextAction>
        )}
        {canConclude && (
          <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "new-step", prefill: { conclusion: refOf(node) } })}>
            Add a reasoning step concluding here
          </TextAction>
        )}
        {canPremise && (
          <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "use-as-premise", premise: refOf(node) })}>
            Use as a premise of…
          </TextAction>
        )}
      </RecordSection>
      {node.kind === "pin" && (
        <PanelSection title="Role">
          <div className="an-pad">
            {role ? <span>{role.charAt(0).toUpperCase() + role.slice(1)}</span> : <span className="an-none">No role recorded.</span>}
            <p className="an-note">One authority can support one step and distinguish or limit another. It is linked to reasoning, not as proof of a fact.</p>
          </div>
        </PanelSection>
      )}
      <FlagList ctx={ctx} flags={node.flags} />
      <RelatedSteps ctx={ctx} node={node} />
    </>
  );
}

function pinRole(ctx: Ctx, node: ProofNode): string | null {
  const d = node.detail?.role;
  if (typeof d === "string") return d;
  return ctx.proof?.edges.find((e) => e.kind === "GOVERNED_BY" && e.source === node.id)?.role ?? null;
}

// ---------------------------------------------------------------- reasoning step

function useStep(code: string, localId: string | null | undefined) {
  return useQuery({
    queryKey: inferenceKey(code, localId ?? ""),
    queryFn: () => proofApi.inference(code, localId!),
    enabled: !!localId,
    retry: false,
  });
}

function StepView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const { code } = ctx;
  const localId = node.record.local_id ?? null;
  // Once deleted, stop reading it: the view re-renders once more before it unmounts.
  const [gone, setGone] = useState(false);
  const q = useStep(code, gone ? null : localId);
  const step = q.data;
  const review = useMutation({
    mutationFn: (s: "proposed" | "reviewed" | "rejected") => proofApi.updateInference(code, step!.local_id, { revision: step!.revision, review_status: s }),
    onSuccess: () => ctx.afterWrite(),
  });
  const remove = useMutation({
    mutationFn: () => proofApi.deleteInference(code, step!.local_id),
    onSuccess: () => {
      setGone(true);
      ctx.onSelect(null);
      ctx.afterWrite(inferenceKey(code, step!.local_id));
    },
  });
  const removePremise = useMutation({ mutationFn: (id: number) => proofApi.deletePremise(code, id), onSuccess: () => ctx.afterWrite() });
  const removeGroup = useMutation({ mutationFn: (id: number) => proofApi.deleteGroup(code, id), onSuccess: () => ctx.afterWrite() });
  const removeSource = useMutation({ mutationFn: (id: number) => proofApi.deleteSource(code, id), onSuccess: () => ctx.afterWrite() });
  const removePin = useMutation({ mutationFn: (id: number) => proofApi.removeAuthorityUse(code, id), onSuccess: () => ctx.afterWrite() });
  const reload = () => {
    review.reset();
    q.refetch();
  };

  if (!step)
    return (
      <>
        <RecordSection node={node} />
        <FlagList ctx={ctx} flags={node.flags} />
        <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : q.isLoading ? "Loading the step…" : null}</div>
      </>
    );

  const premiseNode = (p: InferencePayload["groups"][number]["premises"][number]) => {
    const id = `${p.kind}:${p.ref_id}`;
    return ctx.nodes.has(id) ? id : null;
  };
  const flags = step.flags.length ? step.flags : node.flags;
  return (
    <>
      <PanelSection title={`Reasoning step ${step.local_id}`}>
        <div className="an-pad">
          <div className="pfi-reasoning">{step.reasoning}</div>
          <PropertyList labelWidth={104}>
            <Prop label="Concludes">{step.conclusion.local_id ? `${step.conclusion.local_id} · ${step.conclusion.label}` : step.conclusion.label}</Prop>
            <Prop label="Put forward by">{step.proponent ? `${step.proponent.name}${step.proponent.role ? ` (${step.proponent.role})` : ""}` : "My working step (no party)"}</Prop>
            <Prop label="Argument">{step.argument ? `${step.argument.title} (${SIDE_WORD[step.argument.side] ?? step.argument.side})` : null}</Prop>
            {node.href && (
              <Prop label="Record">
                <Link to={node.href}>Open the record</Link>
              </Prop>
            )}
          </PropertyList>
          <div className="an-actions">
            <TextAction icon={<EditOutlined />} onClick={() => ctx.setMode({ kind: "edit-step", step: step.local_id })}>Edit reasoning</TextAction>
            <TextAction onClick={() => ctx.setMode({ kind: "challenge", step: step.local_id, prefill: { kind: "undercutting" } })}>
              Challenge this step
            </TextAction>
            <TextAction onClick={() => ctx.setMode({ kind: "challenge", step: step.local_id, prefill: { kind: "rebuttal" } })}>
              Challenge its conclusion
            </TextAction>
            <Popconfirm title={`Delete ${step.local_id}?`} description="Its premise groups, cited sources and challenges go with it. The records it links stay."
              okText="Delete" onConfirm={() => remove.mutate()}>
              <TextAction icon={<DeleteOutlined />}>Delete</TextAction>
            </Popconfirm>
          </div>
          <WriteError error={remove.error} />
        </div>
      </PanelSection>
      <FlagList ctx={ctx} flags={flags} />
      <PanelSection title="Review">
        <div className="an-pad">
          <ReviewControl status={step.review_status} what="reasoning step" pending={review.isPending} error={review.error}
            onReload={reload} onSet={(s) => review.mutate(s)} />
        </div>
      </PanelSection>
      <PanelSection title="Premises" count={step.groups.reduce((n, g) => n + g.premises.length, 0)}
        extra={<TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "add-group", step: step.local_id })}>Add group</TextAction>}>
        <div className="an-pad">
          <p className="an-note">Every group that is not context is needed; the groups combine together.</p>
          {step.groups.map((g) => (
            <div key={g.id} className="pfi-group-view" role="group" aria-label={`Group ${g.label}`}>
              <div className="pfi-group-title">
                <b>Group {g.label}</b> · {g.kind_label || groupKindLabel(g.kind)}
                <span className="an-note"> — {GROUP_KIND_OPTIONS.find((o) => o.value === g.kind)?.help}</span>
              </div>
              <ol className="pfi-premises">
                {g.premises.map((p) => {
                  const nid = premiseNode(p);
                  return (
                    <li key={p.id} className="pfi-premise">
                      <div className="pfi-source-head">
                        {nid ? (
                          <button type="button" className="cl-act pfi-grow pfi-left" onClick={() => ctx.onSelect(nid)}>{p.label}</button>
                        ) : (
                          <span className="pfi-grow">{p.label}</span>
                        )}
                      </div>
                      {p.note && <div className="an-note">{p.note}</div>}
                      <div className="pfi-row-actions">
                        <TextAction onClick={() => ctx.setMode({ kind: "premise-note", step: step.local_id, premise: { id: p.id, note: p.note } })}>Note</TextAction>
                        <TextAction onClick={() => ctx.setMode({ kind: "challenge", step: step.local_id, prefill: { kind: "contrary_premise", premiseId: p.id } })}>
                          Challenge this premise
                        </TextAction>
                        <Popconfirm title="Remove this premise from the step?" description="The record itself stays." okText="Remove"
                          onConfirm={() => removePremise.mutate(p.id)}>
                          <TextAction icon={<DeleteOutlined />}>Remove</TextAction>
                        </Popconfirm>
                      </div>
                    </li>
                  );
                })}
                {g.premises.length === 0 && <li className="an-none">No premise in this group yet.</li>}
              </ol>
              <div className="pfi-row-actions">
                <TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "add-premise", step: step.local_id, groupId: g.id })}>Add premise</TextAction>
                <Popconfirm title={`Remove group ${g.label}?`} description="Its premises are removed from the step; the records stay." okText="Remove"
                  onConfirm={() => removeGroup.mutate(g.id)}>
                  <TextAction icon={<DeleteOutlined />}>Remove group</TextAction>
                </Popconfirm>
              </div>
            </div>
          ))}
          <WriteError error={removePremise.error ?? removeGroup.error} />
        </div>
      </PanelSection>
      <PanelSection title="Cited sources" count={step.sources.length}
        extra={<TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "cite", owner: { inference: step.local_id } })}>Cite source</TextAction>}>
        <SourceList ctx={ctx} sources={step.sources} onRemove={(id) => removeSource.mutate(id)} />
        <div className="an-pad"><WriteError error={removeSource.error} /></div>
      </PanelSection>
      <PanelSection title="Authority" count={step.pinpoints.length}
        extra={<TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "authority", step: step.local_id })}>Link authority</TextAction>}>
        <div className="an-pad an-stack">
          {step.pinpoints.length === 0 && <span className="an-none">No authority linked to this step.</span>}
          {step.pinpoints.map((p) => (
            <div key={p.id} className="pfi-source-head">
              <span className="pfi-grow">
                <b>{p.role.charAt(0).toUpperCase() + p.role.slice(1)}</b> · {p.label}
              </span>
              <Popconfirm title="Unlink this authority from the step?" okText="Unlink" onConfirm={() => removePin.mutate(p.id)}>
                <TextAction icon={<DeleteOutlined />}>Unlink</TextAction>
              </Popconfirm>
            </div>
          ))}
          <WriteError error={removePin.error} />
        </div>
      </PanelSection>
      <PanelSection title="Challenges" count={step.challenges.length}>
        <div className="an-pad an-stack">
          {step.challenges.length === 0 && <span className="an-none">No challenge recorded.</span>}
          {step.challenges.map((c) => {
            const id = `challenge:${c.id}`;
            const premise = c.target_premise ? step.groups.flatMap((g) => g.premises).find((p) => p.id === c.target_premise) : undefined;
            return (
              <div key={c.id} className="pfi-challenge-row">
                <button type="button" className="cl-act pfi-left" disabled={!ctx.nodes.has(id)} onClick={() => ctx.onSelect(id)}>
                  <b>{c.kind_label || challengeKindLabel(c.kind)}</b>
                  {premise ? ` of premise ${shorten(premise.label, 50)}` : ""} · {REVIEW_TEXT[c.review_status] ?? c.review_status}
                </button>
                <div className="an-note">{shorten(c.reasoning, 200)}</div>
              </div>
            );
          })}
        </div>
      </PanelSection>
    </>
  );
}

function SourceList({ ctx, sources, onRemove }: { ctx: Ctx; sources: InferencePayload["sources"]; onRemove: (id: number) => void }) {
  if (!sources.length) return <div className="an-pad an-none">No source cited.</div>;
  return (
    <ul className="an-uses an-pad">
      {sources.map((s) => {
        const use = s.evidence_use_id ? ctx.data.uses.find((u) => u.id === s.evidence_use_id) : undefined;
        // The payload carries its own reader link; fall back to the evidence use list.
        const link = (s as { source?: { label: string; version: number; page: number | null; anchor: number } | null }).source
          ?? (use ? { label: use.label, version: use.version, page: use.page_start, anchor: use.anchor_id } : null);
        const dot = s.direction === "supports" ? "supports" : s.direction === "challenges" ? "contradicts" : "context";
        return (
          <li key={s.id} className="pfi-source">
            <div className="pfi-source-head">
              <Dot kind={dot} label={directionWord(s.direction)} />
              <span className="pfi-grow">
                {directionWord(s.direction)} · <span className="mono">{s.label}{s.page_start ? ` p. ${s.page_start}` : ""}</span>
              </span>
              {link && (
                <TextAction icon={<FileSearchOutlined />} onClick={() => ctx.onOpenSource(link)}>
                  Open
                </TextAction>
              )}
              <Popconfirm title="Remove this cited source?" description="The passage and its evidence use stay." okText="Remove" onConfirm={() => onRemove(s.id)}>
                <TextAction icon={<DeleteOutlined />} aria-label="Remove cited source" />
              </Popconfirm>
            </div>
            {s.explanation && <div className="an-note">{s.explanation}</div>}
          </li>
        );
      })}
    </ul>
  );
}

// ---------------------------------------------------------------- challenge

function ChallengeView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
  const { code } = ctx;
  const [gone, setGone] = useState(false);
  const q = useQuery({
    queryKey: challengeKey(code, node.record.id),
    queryFn: () => proofApi.challenge(code, node.record.id),
    retry: false,
    enabled: !gone,
  });
  const c = q.data;
  const review = useMutation({
    mutationFn: (s: string) => proofApi.updateChallenge(code, c!.id, { revision: c!.revision, review_status: s }),
    onSuccess: () => ctx.afterWrite(),
  });
  const remove = useMutation({
    mutationFn: () => proofApi.deleteChallenge(code, c!.id),
    onSuccess: () => {
      setGone(true);
      ctx.onSelect(null);
      ctx.afterWrite(challengeKey(code, c!.id));
    },
  });
  const removeSource = useMutation({ mutationFn: (id: number) => proofApi.deleteSource(code, id), onSuccess: () => ctx.afterWrite() });
  if (!c)
    return (
      <>
        <RecordSection node={node} />
        <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : "Loading the challenge…"}</div>
      </>
    );
  const targetLocal = typeof c.target === "string" ? c.target : c.target.local_id;
  const targetNode = [...ctx.nodes.values()].find((n) => n.kind === "inference" && n.record.local_id === targetLocal);
  const premiseLabel = typeof c.target_premise === "object" && c.target_premise ? c.target_premise.label : undefined;
  const kind = CHALLENGE_KINDS.find((k) => k.value === c.kind);
  return (
    <>
      <PanelSection title="Challenge">
        <div className="an-pad">
          <div className="an-title">{c.kind_label || challengeKindLabel(c.kind)}</div>
          {kind && <p className="an-note">{kind.help}</p>}
          <div className="pfi-reasoning">{c.reasoning}</div>
          <PropertyList labelWidth={104}>
            <Prop label="Challenges">
              {targetNode ? (
                <button type="button" className="cl-act pfi-left" onClick={() => ctx.onSelect(targetNode.id)}>{targetLocal}</button>
              ) : (
                targetLocal
              )}
            </Prop>
            {c.target_premise && <Prop label="Premise">{premiseLabel ?? `Premise ${typeof c.target_premise === "object" ? c.target_premise.id : c.target_premise}`}</Prop>}
            <Prop label="Raised by">{c.by ? (c.by.label ?? `${c.by.kind} ${c.by.id}`) : null}</Prop>
            <Prop label="Put forward by">{c.proponent ? c.proponent.name : "Working note (no party)"}</Prop>
            {node.href && (
              <Prop label="Record">
                <Link to={node.href}>Open the record</Link>
              </Prop>
            )}
          </PropertyList>
          <div className="an-actions">
            <Popconfirm title="Delete this challenge?" description="The step it challenges and every source stay as they are." okText="Delete"
              onConfirm={() => remove.mutate()}>
              <TextAction icon={<DeleteOutlined />}>Delete</TextAction>
            </Popconfirm>
          </div>
          <WriteError error={remove.error} />
        </div>
      </PanelSection>
      <PanelSection title="Review">
        <div className="an-pad">
          <ReviewControl status={c.review_status} what="challenge" pending={review.isPending} error={review.error}
            onReload={() => {
              review.reset();
              q.refetch();
            }}
            onSet={(s) => review.mutate(s)} />
        </div>
      </PanelSection>
      <PanelSection title="Cited sources" count={c.sources?.length ?? 0}
        extra={<TextAction icon={<PlusOutlined />} onClick={() => ctx.setMode({ kind: "cite", owner: { challenge: c.id } })}>Cite source</TextAction>}>
        <SourceList ctx={ctx} sources={c.sources ?? []} onRemove={(id) => removeSource.mutate(id)} />
        <div className="an-pad"><WriteError error={removeSource.error} /></div>
      </PanelSection>
    </>
  );
}

// ---------------------------------------------------------------- edge

function edgeSentence(e: ProofEdge, s: string, t: string): string {
  switch (e.kind) {
    case "PREMISE": {
      const g = e.group;
      if (!g) return `${s} is a premise of ${t}.`;
      const k = g.kind === "joint" ? "a jointly required premise" : g.kind === "alternative" ? "one of the alternative premises (any one is enough)" : "context for";
      return g.kind === "context" ? `${s} is context for ${t} (group ${g.label}); it is not needed.` : `${s} is ${k} of ${t} (group ${g.label}).`;
    }
    case "CONCLUDES":
      return `${s} concludes on ${t}.`;
    case "SUPPORTS":
      return `${s} is used as supporting ${t}.`;
    case "CONTRADICTS":
      return `${s} is used as contradicting ${t}.`;
    case "QUALIFIES":
      return `${s} is used as qualifying ${t}.`;
    case "PART_OF":
      return `${s} is an element of ${t}.`;
    case "RELATES_TO_ISSUE":
      return `${s} is linked to the element ${t}.`;
    case "IN_ARGUMENT":
      return `${s} is part of the argument ${t}.`;
    case "CITES":
      return `${s} is cited by ${t}${e.role ? ` as ${directionWord(e.role).toLowerCase()}` : ""}.`;
    case "RAISES":
      return `${s} raises the challenge ${t}.`;
    case "REBUTS":
      return `${s} disputes the conclusion ${t}.`;
    case "UNDERCUTS":
      return `${s} disputes that the step ${t} follows from its premises.`;
    case "CHALLENGES_PREMISE":
      return `${s} disputes the premise ${t}.`;
    case "GOVERNED_BY":
      return `${s} is cited for ${t}${e.role ? ` (${e.role})` : ""}.`;
    default:
      return `${s} → ${t}.`;
  }
}

function EdgeView({ ctx, edge }: { ctx: Ctx; edge: ProofEdge }) {
  const s = ctx.nodes.get(edge.source);
  const t = ctx.nodes.get(edge.target);
  return (
    <PanelSection title="Connection">
      <div className="an-pad">
        <p className="pfi-sentence">{edgeSentence(edge, nameOf(s, edge.source), nameOf(t, edge.target))}</p>
        <PropertyList labelWidth={92}>
          <Prop label="From">
            <button type="button" className="cl-act pfi-left" onClick={() => ctx.onSelect(edge.source)}>
              {s ? `${KIND_WORD[s.kind]}: ${shorten(s.label, 80)}` : edge.source}
            </button>
          </Prop>
          <Prop label="To">
            <button type="button" className="cl-act pfi-left" onClick={() => ctx.onSelect(edge.target)}>
              {t ? `${KIND_WORD[t.kind]}: ${shorten(t.label, 80)}` : edge.target}
            </button>
          </Prop>
          {edge.label && <Prop label="Label">{edge.label}</Prop>}
          {edge.group && <Prop label="Group">{`${edge.group.label} · ${edge.group.kind_label || groupKindLabel(edge.group.kind)}`}</Prop>}
          {edge.role && edge.kind !== "CITES" && <Prop label="Role">{edge.role.replace(/_/g, " ")}</Prop>}
          {edge.review_status && <Prop label="Review">{REVIEW_TEXT[edge.review_status] ?? edge.review_status}</Prop>}
        </PropertyList>
        <p className="an-note">A connection records what someone put forward. It is not a finding.</p>
      </div>
    </PanelSection>
  );
}

// ---------------------------------------------------------------- forms

function StepLoader({ ctx, localId, children }: { ctx: Ctx; localId: string; children: (s: InferencePayload, reload: () => void) => ReactNode }) {
  const q = useStep(ctx.code, localId);
  if (q.data) return <>{children(q.data, () => q.refetch())}</>;
  return <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : "Loading the step…"}</div>;
}

function ModeView({ ctx, mode, back }: { ctx: Ctx; mode: Exclude<Mode, { kind: "view" }>; back: () => void }) {
  const { code, data } = ctx;
  const done = () => {
    ctx.afterWrite();
    back();
  };
  switch (mode.kind) {
    case "connect":
      return <ConnectView ctx={ctx} source={mode.source} target={mode.target} back={back} />;
    case "new-step":
      return (
        <PanelSection title="New reasoning step">
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <InferenceForm code={code} data={data} prefill={mode.prefill} onCancel={back}
            onDone={(p) => {
              ctx.afterWrite();
              back();
              ctx.onSelect(`inference:${p.id}`);
            }} />
        </PanelSection>
      );
    case "edit-step":
      return (
        <PanelSection title={`Edit ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s, reload) => <EditInferenceForm code={code} data={data} step={s} onDone={done} onCancel={back} onReload={reload} />}
          </StepLoader>
        </PanelSection>
      );
    case "add-group":
      return (
        <PanelSection title={`Add a premise group to ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>{(s) => <AddGroupForm code={code} step={s} onDone={done} onCancel={back} />}</StepLoader>
        </PanelSection>
      );
    case "add-premise":
      return (
        <PanelSection title={`Add a premise to ${mode.step}`}>
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s) => <AddPremiseForm code={code} data={data} step={s} groupId={mode.groupId} fixed={mode.fixed} onDone={done} onCancel={back} />}
          </StepLoader>
        </PanelSection>
      );
    case "premise-note":
      return (
        <PanelSection title={`Note on a premise of ${mode.step}`}>
          <PremiseNoteForm code={code} premise={mode.premise} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "use-as-premise":
      return (
        <PanelSection title="Use as a premise">
          <UseAsPremiseForm code={code} data={data} premise={mode.premise} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "challenge":
      return (
        <PanelSection title={`Challenge ${mode.step}`}>
          {mode.intro && <p className="an-pad an-note">{mode.intro}</p>}
          <StepLoader ctx={ctx} localId={mode.step}>
            {(s) => (
              <ChallengeForm code={code} data={data} target={s} prefill={mode.prefill} onCancel={back}
                onDone={() => {
                  ctx.afterWrite();
                  back();
                  ctx.onSelect(`inference:${s.id}`);
                }} />
            )}
          </StepLoader>
        </PanelSection>
      );
    case "cite":
      return (
        <PanelSection title="Cite a source">
          <CiteSourceForm code={code} data={data} owner={mode.owner} onDone={done} onCancel={back} />
        </PanelSection>
      );
    case "authority":
      return (
        <PanelSection title={`Link authority to ${mode.step}`}>
          <StepLoader ctx={ctx} localId={mode.step}>{(s) => <AuthorityLinkForm code={code} step={s} onDone={done} onCancel={back} />}</StepLoader>
        </PanelSection>
      );
  }
}

// ---------------------------------------------------------------- drawn connections

type Decision =
  | { kind: "step"; premise: string; conclusion: string; existing: ProofNode[] }
  | { kind: "into-step"; step: ProofNode; canPremise: boolean; by: string }
  | { kind: "refuse"; why: string };

function decide(ctx: Ctx, sourceId: string, targetId: string): Decision {
  const s = ctx.nodes.get(sourceId);
  const t = ctx.nodes.get(targetId);
  if (!s || !t) return { kind: "refuse", why: "One end of the connection is not on the map any more." };
  if (s.id === t.id) return { kind: "refuse", why: "A record cannot be connected to itself." };
  const premiseKinds: ProofNodeKind[] = ["prop", "use", "inference"];
  if (premiseKinds.includes(s.kind) && (t.kind === "prop" || t.kind === "element" || t.kind === "claim")) {
    const existing = (ctx.proof?.edges ?? [])
      .filter((e) => e.kind === "CONCLUDES" && e.target === t.id && e.source !== s.id)
      .map((e) => ctx.nodes.get(e.source))
      .filter((n): n is ProofNode => !!n && !!n.record.local_id);
    return { kind: "step", premise: refOf(s), conclusion: refOf(t), existing };
  }
  if ([...premiseKinds, "argument"].includes(s.kind) && t.kind === "inference") {
    return { kind: "into-step", step: t, canPremise: s.kind !== "argument", by: refOf(s) };
  }
  if (s.kind === "element" || s.kind === "claim")
    return {
      kind: "refuse",
      why: `${KIND_WORD[s.kind]}s are what reasoning concludes on, not premises. Draw from a proposition, evidence use or step to it instead.`,
    };
  if (t.kind === "use" || t.kind === "anchor")
    return { kind: "refuse", why: "A source passage is cited by reasoning; nothing concludes on it. Draw from the source to a proposition or step instead." };
  if (s.kind === "pin" || t.kind === "pin")
    return { kind: "refuse", why: "Authority is linked from a reasoning step: select the step and choose “Link authority”." };
  if (s.kind === "challenge" || t.kind === "challenge")
    return { kind: "refuse", why: "A challenge is changed from its own details: select it to review it, cite a source or delete it." };
  return {
    kind: "refuse",
    why: `A ${KIND_WORD[s.kind].toLowerCase()} cannot be connected to a ${KIND_WORD[t.kind].toLowerCase()} on this map. A connection becomes either a reasoning step (from a proposition, evidence use or step to a proposition, element or allegation) or a premise or challenge of an existing step.`,
  };
}

function ConnectView({ ctx, source, target, back }: { ctx: Ctx; source: string; target: string; back: () => void }) {
  const d = decide(ctx, source, target);
  const s = ctx.nodes.get(source);
  const t = ctx.nodes.get(target);
  const sn = nameOf(s, source);
  const tn = nameOf(t, target);
  if (d.kind === "refuse")
    return (
      <PanelSection title="This connection can't be made">
        <div className="an-pad">
          <p className="pfi-sentence" role="status">{d.why}</p>
          <p className="an-note">Nothing was changed.</p>
          <Button size="small" onClick={back}>Close</Button>
        </div>
      </PanelSection>
    );
  if (d.kind === "into-step") {
    const local = d.step.record.local_id ?? "";
    return (
      <PanelSection title={`Connect ${sn} to ${tn}`}>
        <div className="an-pad">
          <p className="pfi-sentence" role="status">
            You drew a line from {sn} to the reasoning step {tn}. Choose what it means:
          </p>
          <div className="pfi-choices">
            <Button size="small"
              onClick={() => ctx.setMode({
                kind: "challenge", step: local, prefill: { kind: "undercutting", by: d.by },
                intro: `${sn} is recorded as raising the challenge. Nothing changes in ${tn} or in any evidence.`,
              })}>
              Challenge this step
            </Button>
            {d.canPremise && (
              <Button size="small"
                onClick={() => ctx.setMode({ kind: "add-premise", step: local, fixed: d.by, intro: `${sn} becomes a premise of ${tn}. Choose its group.` })}>
                Add as premise
              </Button>
            )}
            <Button size="small" type="text" onClick={back}>Cancel</Button>
          </div>
          {!d.canPremise && <p className="an-note">An argument can challenge a step; it cannot be a premise. Add its propositions as premises instead.</p>}
        </div>
      </PanelSection>
    );
  }
  return (
    <>
      <PanelSection title="Create a reasoning step">
        <div className="an-pad">
          <p className="pfi-sentence" role="status">
            You drew a line from {sn} to {tn}. A line between records is saved as a reasoning step: {sn} as a jointly required
            premise (group A) and {tn} as its conclusion. Write the reasoning and add any other premises it needs.
          </p>
          {d.existing.length > 0 && (
            <>
              <p className="an-note">Or add {sn} as a premise to an existing step concluding on {tn}:</p>
              <div className="pfi-choices">
                {d.existing.map((n) => (
                  <Button key={n.id} size="small"
                    onClick={() => ctx.setMode({ kind: "add-premise", step: n.record.local_id!, fixed: d.premise, intro: `${sn} becomes a premise of ${n.record.local_id}. Choose its group.` })}>
                    Add as premise to {n.record.local_id}
                  </Button>
                ))}
              </div>
            </>
          )}
        </div>
      </PanelSection>
      <PanelSection title="New reasoning step">
        <InferenceForm code={ctx.code} data={ctx.data} prefill={{ conclusion: d.conclusion, premises: [d.premise] }} onCancel={back}
          onDone={(p) => {
            ctx.afterWrite();
            back();
            ctx.onSelect(`inference:${p.id}`);
          }} />
      </PanelSection>
    </>
  );
}

