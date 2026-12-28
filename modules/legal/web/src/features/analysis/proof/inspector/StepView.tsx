import { AimOutlined, DeleteOutlined, EditOutlined, ExclamationCircleOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Button, Popconfirm } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../../../claims/menuKit";
import { TextAction } from "../../../claims/ui";
import { WriteError } from "../forms/common";
import { ReviewControl } from "../forms/StepForms";
import { challengeKindLabel, groupKindLabel, GROUP_KIND_OPTIONS, inferenceKey, proofApi, REVIEW_TEXT, shorten } from "../mutations";
import type { InferencePayload, ProofNode } from "../types";
import { refOf, SIDE_WORD, useStep, type Ctx } from "./context";
import { FlagList, FlagsChip, RecordHead, SourceList } from "./parts";

type Group = InferencePayload["groups"][number];

/** One premise group: what it needs, its premises, and what can be done with each. */
function PremiseGroup({ ctx, step, group: g, onRemove, onRemovePremise }: {
  ctx: Ctx; step: string; group: Group; onRemove: () => void; onRemovePremise: (id: number) => void;
}) {
  const kit = useMenuKit();
  return (
    <div className="pfi-group-view" role="group" aria-label={`Group ${g.label}`}>
      <div className="pfi-group-title">
        <b>Group {g.label}</b>{" "}
        <span className="cl-meta" title={GROUP_KIND_OPTIONS.find((o) => o.value === g.kind)?.help}>{g.kind_label || groupKindLabel(g.kind)}</span>
        <span className="pfi-group-acts">
          <TextAction className="cl-link" onClick={() => ctx.setMode({ kind: "add-premise", step, groupId: g.id })}>Add premise</TextAction>
          <MoreMenu label={`More actions for group ${g.label}`} items={[{
            key: "remove", label: "Remove group…", icon: <DeleteOutlined />, danger: true,
            onSelect: () => kit.confirm({
              title: `Remove group ${g.label}?`, content: "Its premises are removed from the step; the records stay.",
              okText: "Remove", onOk: onRemove,
            }),
          }]} />
        </span>
      </div>
      <ol className="pfi-premises">
        {g.premises.map((p) => {
          const id = `${p.kind}:${p.ref_id}`;
          return (
            <li key={p.id} className="pfi-premise">
              <div className="pfi-source-head">
                <span className="pfi-grow">
                  {ctx.nodes.has(id)
                    ? <button type="button" className="ref-link pfi-ref" onClick={() => ctx.onSelect(id)}>{p.label}</button>
                    : p.label}
                </span>
                <MoreMenu label={`More actions for the premise ${shorten(p.label, 40)}`} items={[
                  { key: "challenge", label: "Challenge this premise…", icon: <ExclamationCircleOutlined />,
                    onSelect: () => ctx.setMode({ kind: "challenge", step, prefill: { kind: "contrary_premise", premiseId: p.id } }) },
                  { key: "note", label: p.note ? "Edit note…" : "Add note…", icon: <EditOutlined />,
                    onSelect: () => ctx.setMode({ kind: "premise-note", step, premise: { id: p.id, note: p.note } }) },
                  { type: "divider" },
                  { key: "remove", label: "Remove from the step…", icon: <DeleteOutlined />, danger: true,
                    onSelect: () => kit.confirm({
                      title: "Remove this premise from the step?", content: "The record itself stays.", okText: "Remove",
                      onOk: () => onRemovePremise(p.id),
                    }) },
                ]} />
              </div>
              {p.note && <div className="an-note">{p.note}</div>}
            </li>
          );
        })}
        {g.premises.length === 0 && <li className="an-none">No premise in this group yet.</li>}
      </ol>
    </div>
  );
}

/** A reasoning step: the reasoning, what it needs, what it leads to, its law and sources, and how it is challenged. */
export function StepView({ ctx, node }: { ctx: Ctx; node: ProofNode }) {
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

  const kit = useMenuKit();

  if (!step)
    return (
      <>
        <RecordHead node={node} />
        <FlagList ctx={ctx} flags={node.flags} />
        <div className="an-pad an-note">{q.isError ? <WriteError error={q.error} /> : q.isLoading ? "Loading the step…" : null}</div>
      </>
    );

  const flags = step.flags.length ? step.flags : node.flags;
  const conclusion = `${step.conclusion.kind}:${step.conclusion.id}`;
  const conclusionText = step.conclusion.local_id && !step.conclusion.label.startsWith(step.conclusion.local_id)
    ? `${step.conclusion.local_id} · ${step.conclusion.label}` : step.conclusion.label;
  const by = step.proponent ? `put forward by ${step.proponent.name}` : "my working step (no party)";
  return (
    <>
      <ItemHead
        label={node.href ? <Link className="ref-link" to={node.href} title="Open the record"><span className="id">{step.local_id}</span></Link>
          : <span className="id">{step.local_id}</span>}
        meta={`Reasoning step · ${by}`}
        title={step.reasoning}
        status={flags.length ? <FlagsChip n={flags.length} /> : undefined}
        actions={
          <>
            <Button icon={<EditOutlined />} title="Edit reasoning" onClick={() => ctx.setMode({ kind: "edit-step", step: step.local_id })}>Edit</Button>
            <Button icon={<AimOutlined />} onClick={() => ctx.onScope("inference", step.local_id)}>Show only this step</Button>
            <MoreMenu label={`More actions for ${step.local_id}`} items={[
              { key: "undercut", label: "Challenge this step…", icon: <ExclamationCircleOutlined />,
                onSelect: () => ctx.setMode({ kind: "challenge", step: step.local_id, prefill: { kind: "undercutting" } }) },
              { key: "rebut", label: "Challenge its conclusion…", icon: <ExclamationCircleOutlined />,
                onSelect: () => ctx.setMode({ kind: "challenge", step: step.local_id, prefill: { kind: "rebuttal" } }) },
              { key: "ruling", label: "Add a court ruling on this…", icon: <PlusOutlined />,
                onSelect: () => ctx.setMode({ kind: "ruling-link", target: refOf(node) }) },
              { type: "divider" },
              { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true,
                onSelect: () => kit.confirm({
                  title: `Delete ${step.local_id}?`,
                  content: "Its premise groups, cited sources and challenges go with it. The records it links stay.",
                  okText: "Delete", onOk: () => remove.mutate(),
                }) },
            ]} />
          </>
        }
      >
        <WriteError error={remove.error} />
      </ItemHead>
      <FlagList ctx={ctx} flags={flags} />
      <PanelSection title="What it needs"
        extra={<TextAction className="cl-link" onClick={() => ctx.setMode({ kind: "add-group", step: step.local_id })}>Add group</TextAction>}>
        <div className="an-pad" title="Every group that is not context is needed; the groups combine together.">
          {step.groups.length === 0 && <span className="an-none">No premise yet.</span>}
          {step.groups.map((g) => (
            <PremiseGroup key={g.id} ctx={ctx} step={step.local_id} group={g} onRemove={() => removeGroup.mutate(g.id)}
              onRemovePremise={(id) => removePremise.mutate(id)} />
          ))}
          <WriteError error={removePremise.error ?? removeGroup.error} />
        </div>
      </PanelSection>
      <PanelSection title="Leads to">
        <div className="an-pad">
          {ctx.nodes.has(conclusion)
            ? <button type="button" className="ref-link pfi-ref" onClick={() => ctx.onSelect(conclusion)}>{conclusionText}</button>
            : conclusionText}
        </div>
      </PanelSection>
      <PanelSection title="Cited sources" count={step.sources.length || undefined}
        extra={<TextAction className="cl-link" onClick={() => ctx.setMode({ kind: "cite", owner: { inference: step.local_id } })}>Cite source</TextAction>}>
        <SourceList ctx={ctx} sources={step.sources} onRemove={(id) => removeSource.mutate(id)} />
        <WriteError error={removeSource.error} />
      </PanelSection>
      <PanelSection title="Law relied on" count={step.pinpoints.length || undefined}
        extra={<TextAction className="cl-link" onClick={() => ctx.setMode({ kind: "authority", step: step.local_id })}>Link authority</TextAction>}>
        <div className="an-pad an-stack">
          {step.pinpoints.length === 0 && <span className="an-none">No authority linked to this step.</span>}
          {step.pinpoints.map((p) => {
            const role = p.role.charAt(0).toUpperCase() + p.role.slice(1);
            return (
              <div key={p.id} className="pfi-source-head">
                <span className="pfi-grow">{p.label} <span className="cl-meta">{role}</span></span>
                <Popconfirm title="Unlink this authority from the step?" okText="Unlink" onConfirm={() => removePin.mutate(p.id)}>
                  <TextAction icon={<DeleteOutlined />} aria-label="Unlink" title="Unlink this authority" />
                </Popconfirm>
              </div>
            );
          })}
          <WriteError error={removePin.error} />
        </div>
      </PanelSection>
      <PanelSection title="Challenges to it" count={step.challenges.length || undefined}>
        <div className="an-pad an-stack">
          {step.challenges.length === 0 && <span className="an-none">No challenge recorded.</span>}
          {step.challenges.map((c) => {
            const id = `challenge:${c.id}`;
            const premise = c.target_premise ? step.groups.flatMap((g) => g.premises).find((p) => p.id === c.target_premise) : undefined;
            return (
              <div key={c.id} className="pfi-challenge-row">
                <button type="button" className="ref-link pfi-ref" disabled={!ctx.nodes.has(id)} onClick={() => ctx.onSelect(id)}>
                  {shorten(c.reasoning, 200)}
                </button>
                <div className="cl-meta">
                  {c.kind_label || challengeKindLabel(c.kind)}
                  {premise ? ` of premise ${shorten(premise.label, 50)}` : ""} · {REVIEW_TEXT[c.review_status] ?? c.review_status}
                </div>
              </div>
            );
          })}
        </div>
      </PanelSection>
      <PanelSection title="Review">
        <div className="an-pad">
          <ReviewControl status={step.review_status} what="reasoning step" pending={review.isPending} error={review.error}
            onReload={reload} onSet={(s) => review.mutate(s)} />
          {step.argument && (
            <PropertyList labelWidth={92}>
              <Prop label="Argument">{`${step.argument.title} (${SIDE_WORD[step.argument.side] ?? step.argument.side})`}</Prop>
            </PropertyList>
          )}
        </div>
      </PanelSection>
    </>
  );
}
