import { useMutation, useQuery } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { PINPOINT_ROLES, type AuthorityDetail, type AuthorityRow, type PinpointRole } from "../../../authorities/types";
import type { GroupKind, InferencePayload } from "../types";
import {
  GROUP_KIND_OPTIONS,
  groupKindLabel,
  inferenceKey,
  proofApi,
  REVIEW_TEXT,
  shorten,
  SOURCE_DIRECTIONS,
  type PickerData,
  type PremiseKind,
  type SourceDirection,
} from "../mutations";
import { Buttons, FormShell, parseRef, RefPicker, WriteError } from "./common";

/** Add a premise group (label + kind) to a step. */
export function AddGroupForm({ code, step, onDone, onCancel }: { code: string; step: InferencePayload; onDone: () => void; onCancel: () => void }) {
  const used = new Set(step.groups.map((g) => g.label));
  const free = Array.from({ length: 26 }, (_, i) => String.fromCharCode(65 + i)).find((l) => !used.has(l)) ?? "";
  const [label, setLabel] = useState(free);
  const [kind, setKind] = useState<GroupKind>("alternative");
  const save = useMutation({ mutationFn: () => proofApi.addGroup(code, step.local_id, { label: label.trim(), kind }), onSuccess: onDone });
  const bad = !label.trim() || used.has(label.trim());
  return (
    <FormShell label="Add premise group" onSubmit={() => !bad && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Label">
          <Input size="small" aria-label="Group label" value={label} maxLength={20} style={{ width: 80 }} onChange={(e) => setLabel(e.target.value)} autoFocus />
        </Prop>
        <Prop label="Kind">
          <Select size="small" aria-label="Group kind" value={kind} style={{ width: 170 }} onChange={setKind}
            options={GROUP_KIND_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} />
        </Prop>
      </PropertyList>
      <p className="an-note">{GROUP_KIND_OPTIONS.find((o) => o.value === kind)?.help} Add its premises next.</p>
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={bad} label="Add group" onCancel={onCancel} />
    </FormShell>
  );
}

/** Add one premise to a step's group. With `fixed`, the premise is given (connect or "use as a premise"). */
export function AddPremiseForm({ code, data, step, groupId, fixed, onDone, onCancel }: {
  code: string;
  data: PickerData;
  step: InferencePayload;
  groupId?: number;
  fixed?: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [group, setGroup] = useState<number | undefined>(groupId ?? step.groups.find((g) => g.kind !== "context")?.id ?? step.groups[0]?.id);
  const [ref, setRef] = useState<string | undefined>(fixed);
  const [note, setNote] = useState("");
  const existing = new Set(step.groups.flatMap((g) => g.premises.map((p) => `${p.kind}:${p.ref_id}`)));
  const conclusion = `${step.conclusion.kind}:${step.conclusion.id}`;
  const self = `inference:${step.id}`;
  const problem = !group
    ? "This step has no premise group; add one first."
    : !ref
      ? "Choose a premise."
      : ref === conclusion
        ? "A premise cannot be the step's own conclusion."
        : ref === self
          ? "A step cannot be its own premise."
          : existing.has(ref)
            ? "This is already a premise of the step."
            : null;
  const save = useMutation({
    mutationFn: () => {
      const r = parseRef(ref!);
      return proofApi.addPremise(code, group!, { kind: r.kind as PremiseKind, id: r.id, ...(note.trim() ? { note: note.trim() } : {}) });
    },
    onSuccess: onDone,
  });
  return (
    <FormShell label={`Add premise to ${step.local_id}`} onSubmit={() => !problem && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Group">
          <Select size="small" aria-label="Premise group" value={group} style={{ width: "100%" }} onChange={setGroup}
            options={step.groups.map((g) => ({ value: g.id, label: `Group ${g.label} · ${groupKindLabel(g.kind)}` }))} />
        </Prop>
        <Prop label="Premise">
          {fixed ? (
            <span><PremiseName data={data} value={fixed} /></span>
          ) : (
            <RefPicker data={data} kinds={["prop", "use", "inference"]} exclude={new Set([...existing, conclusion, self])}
              value={ref} onChange={setRef} label="Premise" placeholder="Proposition, evidence use or step" />
          )}
        </Prop>
        <Prop label="Note">
          <Input size="small" aria-label="Premise note" placeholder="Optional" value={note} onChange={(e) => setNote(e.target.value)} />
        </Prop>
      </PropertyList>
      {ref && problem && <p className="an-note pfi-problem">{problem}</p>}
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={!!problem} label="Add premise" onCancel={onCancel} />
    </FormShell>
  );
}

function PremiseName({ data, value }: { data: PickerData; value: string }) {
  const { kind, id } = parseRef(value);
  if (kind === "prop") {
    const p = data.propositions.find((x) => x.id === id);
    return <>{p ? `${p.local_id} · ${shorten(p.text)}` : value}</>;
  }
  if (kind === "use") {
    const u = data.uses.find((x) => x.id === id);
    return <>{u ? `${u.label}${u.page_start ? ` p. ${u.page_start}` : ""} · ${u.target}` : value}</>;
  }
  const s = data.steps.find((x) => x.id === id);
  return <>{s ? `${s.local_id} · ${shorten(s.reasoning)}` : value}</>;
}

/** "Use as a premise of…": pick an existing step, then its group. */
export function UseAsPremiseForm({ code, data, premise, onDone, onCancel }: {
  code: string;
  data: PickerData;
  premise: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [stepId, setStepId] = useState<string>();
  const step = useQuery({
    queryKey: inferenceKey(code, stepId ?? ""),
    queryFn: () => proofApi.inference(code, stepId!),
    enabled: !!stepId,
  });
  const options = data.steps
    .filter((s) => `inference:${s.id}` !== premise)
    .map((s) => ({ value: s.local_id, label: `${s.local_id} · ${shorten(s.reasoning)} → ${shorten(s.conclusion.label, 40)}` }));
  return (
    <div className="pfi-form">
      <PropertyList labelWidth={84}>
        <Prop label="Step">
          <Select size="small" showSearch optionFilterProp="label" aria-label="Reasoning step" placeholder="Choose a reasoning step"
            style={{ width: "100%" }} value={stepId} onChange={setStepId} options={options} popupMatchSelectWidth={false}
            notFoundContent="No reasoning step yet" />
        </Prop>
      </PropertyList>
      {!stepId && (
        <div className="pfi-buttons">
          <Button size="small" onClick={onCancel}>Cancel</Button>
        </div>
      )}
      {step.data && <AddPremiseForm key={step.data.id} code={code} data={data} step={step.data} fixed={premise} onDone={onDone} onCancel={onCancel} />}
      <WriteError error={step.error} />
    </div>
  );
}

/** Cite a source passage (evidence use) for a step or a challenge. */
export function CiteSourceForm({ code, data, owner, onDone, onCancel }: {
  code: string;
  data: PickerData;
  owner: { inference: string } | { challenge: number };
  onDone: () => void;
  onCancel: () => void;
}) {
  const [ref, setRef] = useState<string>();
  const [direction, setDirection] = useState<SourceDirection>("supports");
  const [explanation, setExplanation] = useState("");
  const save = useMutation({
    mutationFn: () => {
      const body = { evidence_use_id: parseRef(ref!).id, direction, explanation: explanation.trim() };
      return "inference" in owner ? proofApi.addInferenceSource(code, owner.inference, body) : proofApi.addChallengeSource(code, owner.challenge, body);
    },
    onSuccess: onDone,
  });
  return (
    <FormShell label="Cite a source" onSubmit={() => ref && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Passage">
          <RefPicker data={data} kinds={["use"]} value={ref} onChange={setRef} label="Source passage" placeholder="Evidence use" />
        </Prop>
        <Prop label="Bears on it">
          <Select size="small" aria-label="Direction" value={direction} style={{ width: 140 }} onChange={setDirection} options={SOURCE_DIRECTIONS} />
        </Prop>
        <Prop label="Why">
          <Input.TextArea aria-label="Explanation" autoSize={{ minRows: 1, maxRows: 5 }} value={explanation} onChange={(e) => setExplanation(e.target.value)} />
        </Prop>
      </PropertyList>
      <p className="an-note">Citing a passage links to it; the evidence and its existing uses are not changed.</p>
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={!ref} label="Cite" onCancel={onCancel} />
    </FormShell>
  );
}

/** Pin an authority paragraph to a step, with its role (one authority may support one step and distinguish another). */
export function AuthorityLinkForm({ code, step, onDone, onCancel }: { code: string; step: InferencePayload; onDone: () => void; onCancel: () => void }) {
  const [authority, setAuthority] = useState<number>();
  const [pinpoint, setPinpoint] = useState<number>();
  const [role, setRole] = useState<PinpointRole>("supporting");
  const [note, setNote] = useState("");
  const list = useQuery({ queryKey: ["authorities", code, ""], queryFn: () => api<AuthorityRow[]>(`proceedings/${code}/authorities`) });
  const detail = useQuery({
    queryKey: ["authority", code, authority],
    queryFn: () => api<AuthorityDetail>(`proceedings/${code}/authorities/${authority}`),
    enabled: !!authority,
  });
  const save = useMutation({
    mutationFn: () => proofApi.attachAuthority(code, pinpoint!, { inference_id: step.id, role, note: note.trim() }),
    onSuccess: onDone,
  });
  return (
    <FormShell label="Link authority" onSubmit={() => pinpoint && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Authority">
          <Select size="small" showSearch optionFilterProp="label" aria-label="Authority" placeholder="Search by name or citation"
            loading={list.isPending} style={{ width: "100%" }} value={authority}
            onChange={(v: number) => {
              setAuthority(v);
              setPinpoint(undefined);
            }}
            options={(list.data ?? []).map((a) => ({ value: a.id, label: a.citation }))} />
        </Prop>
        <Prop label="Pinpoint">
          <Select size="small" aria-label="Pinpoint" disabled={!detail.data} style={{ width: "100%" }} value={pinpoint} onChange={setPinpoint}
            popupMatchSelectWidth={false}
            notFoundContent="No pinpoints yet: add one on the Authorities page."
            options={(detail.data?.pinpoints ?? []).map((p) => ({ value: p.id, label: `${p.label} — ${shorten(p.proposition, 80)}` }))} />
        </Prop>
        <Prop label="Role">
          <Select size="small" aria-label="Role" value={role} style={{ width: 170 }} onChange={setRole}
            options={PINPOINT_ROLES.map((r) => ({ value: r.value, label: r.label }))} />
        </Prop>
        <Prop label="Note">
          <Input.TextArea aria-label="Note" autoSize={{ minRows: 1, maxRows: 4 }} value={note} onChange={(e) => setNote(e.target.value)} />
        </Prop>
      </PropertyList>
      <p className="an-note">Authority is linked to the reasoning, not as proof that a fact happened.</p>
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={!pinpoint} label="Link authority" onCancel={onCancel} />
    </FormShell>
  );
}

/** Mark a step or challenge reviewed / rejected / back to proposed. Revision-checked; never a court finding. */
export function ReviewControl({ status, onSet, pending, error, onReload, what }: {
  status: string;
  onSet: (s: "proposed" | "reviewed" | "rejected") => void;
  pending: boolean;
  error: unknown;
  onReload: () => void;
  what: string;
}) {
  return (
    <div className="pfi-review">
      <div>
        Review: <b>{REVIEW_TEXT[status] ?? status}</b>
      </div>
      <div className="an-actions">
        {status !== "reviewed" && (
          <Button size="small" loading={pending} onClick={() => onSet("reviewed")}>Mark reviewed</Button>
        )}
        {status !== "rejected" && (
          <Button size="small" loading={pending} onClick={() => onSet("rejected")}>Mark rejected</Button>
        )}
        {status !== "proposed" && (
          <Button size="small" loading={pending} onClick={() => onSet("proposed")}>Back to proposed</Button>
        )}
      </div>
      <p className="an-note">
        Review records that you checked this {what} as recorded. It is not a court finding and does not decide the claim.
      </p>
      <WriteError error={error} onReload={onReload} />
    </div>
  );
}

/** Inline note editor for one premise. */
export function PremiseNoteForm({ code, premise, onDone, onCancel }: {
  code: string;
  premise: { id: number; note: string };
  onDone: () => void;
  onCancel: () => void;
}) {
  const [note, setNote] = useState(premise.note);
  const save = useMutation({ mutationFn: () => proofApi.updatePremise(code, premise.id, { note: note.trim() }), onSuccess: onDone });
  return (
    <FormShell label="Premise note" onSubmit={() => save.mutate()}>
      <Input size="small" aria-label="Premise note" value={note} onChange={(e) => setNote(e.target.value)} autoFocus />
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} label="Save note" onCancel={onCancel} />
    </FormShell>
  );
}
