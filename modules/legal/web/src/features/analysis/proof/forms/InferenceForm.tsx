import { useMutation } from "@tanstack/react-query";
import { Input, Select } from "antd";
import { useState } from "react";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../../claims/ui";
import type { GroupKind, InferencePayload } from "../types";
import {
  GROUP_KIND_OPTIONS,
  proofApi,
  shorten,
  type ConclusionKind,
  type PickerData,
  type PremiseKind,
} from "../mutations";
import {
  Buttons,
  FormShell,
  NotAFinding,
  parseRef,
  PartySelect,
  refLabel,
  RefPicker,
  sourcesBody,
  SourcesEditor,
  WriteError,
  type SourceDraft,
} from "./common";

/** Conclusion value: "claim:<id>" | "element:<id>" | "prop:<id>" (database ids, like proof node ids). */
export type ConclusionValue = string;

interface GroupDraft {
  key: number;
  label: string;
  kind: GroupKind;
  premises: { ref: string; note: string }[];
}

export interface InferencePrefill {
  conclusion?: ConclusionValue;
  /** Premises for group A (jointly required), as node ids ("prop:12", "use:30", "inference:4"). */
  premises?: string[];
  argumentId?: number | null;
}

const nextLabel = (groups: GroupDraft[]) => {
  for (let i = 0; i < 26; i++) {
    const l = String.fromCharCode(65 + i);
    if (!groups.some((g) => g.label === l)) return l;
  }
  return String(groups.length + 1);
};

export function conclusionOptions(data: PickerData) {
  const out = [];
  if (data.claim) out.push({ label: "Allegation", options: [{ value: `claim:${data.claim.id}`, label: `${data.claim.local_id} · ${shorten(data.claim.title)}` }] });
  else if (data.claims.length)
    out.push({ label: "Allegations", options: data.claims.map((c) => ({ value: `claim:${c.id}`, label: `${c.local_id} · ${shorten(c.title)}` })) });
  if (data.elements.length)
    out.push({ label: "Elements", options: data.elements.map((e) => ({ value: `element:${e.id}`, label: shorten(e.label) })) });
  if (data.propositions.length)
    out.push({
      label: "Propositions",
      options: data.propositions.map((p) => ({ value: `prop:${p.id}`, label: `${p.local_id} · ${shorten(p.text)}` })),
    });
  return out;
}

/** Grouped premises: every non-context group is needed; inside a group the kind says whether all or any one is. */
function GroupEditor({ data, groups, onChange, exclude }: {
  data: PickerData;
  groups: GroupDraft[];
  onChange: (g: GroupDraft[]) => void;
  exclude: Set<string>;
}) {
  const set = (i: number, patch: Partial<GroupDraft>) => onChange(groups.map((g, j) => (j === i ? { ...g, ...patch } : g)));
  return (
    <div className="pfi-groups">
      {groups.map((g, i) => (
        <fieldset key={g.key} className="pfi-group">
          <legend className="pfi-group-head">
            <span>Group</span>
            <Input size="small" aria-label={`Group ${g.label} label`} value={g.label} style={{ width: 56 }} maxLength={20}
              onChange={(e) => set(i, { label: e.target.value })} />
            <Select size="small" aria-label={`Group ${g.label} kind`} value={g.kind} style={{ width: 150 }}
              onChange={(k: GroupKind) => set(i, { kind: k })} options={GROUP_KIND_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} />
            {groups.length > 1 && (
              <TextAction aria-label={`Remove group ${g.label}`} onClick={() => onChange(groups.filter((_, j) => j !== i))}>
                Remove group
              </TextAction>
            )}
          </legend>
          <div className="an-note">{GROUP_KIND_OPTIONS.find((o) => o.value === g.kind)?.help}</div>
          <ol className="pfi-premises">
            {g.premises.map((p, k) => (
              <li key={p.ref} className="pfi-premise">
                <div className="pfi-source-head">
                  <span className="pfi-grow">{refLabel(data, p.ref)}</span>
                  <TextAction aria-label="Remove premise"
                    onClick={() => set(i, { premises: g.premises.filter((_, j) => j !== k) })}>
                    Remove
                  </TextAction>
                </div>
                <Input size="small" aria-label="Premise note" placeholder="Note (optional)" value={p.note}
                  onChange={(e) => set(i, { premises: g.premises.map((x, j) => (j === k ? { ...x, note: e.target.value } : x)) })} />
              </li>
            ))}
          </ol>
          <RefPicker
            data={data}
            kinds={["prop", "use", "inference"]}
            exclude={new Set([...exclude, ...g.premises.map((p) => p.ref)])}
            label={`Add premise to group ${g.label}`}
            placeholder="Add a premise: proposition, evidence use or step…"
            value={undefined}
            onChange={(v) => v && set(i, { premises: [...g.premises, { ref: v, note: "" }] })}
          />
        </fieldset>
      ))}
      <TextAction onClick={() => onChange([...groups, { key: Date.now(), label: nextLabel(groups), kind: "joint", premises: [] }])}>
        Add group
      </TextAction>
    </div>
  );
}

/** Create a reasoning step: an attributed move from grouped premises to one conclusion, with cited sources. */
export function InferenceForm({ code, data, prefill, onDone, onCancel }: {
  code: string;
  data: PickerData;
  prefill?: InferencePrefill;
  onDone: (p: InferencePayload) => void;
  onCancel: () => void;
}) {
  const [conclusion, setConclusion] = useState<string | undefined>(prefill?.conclusion);
  const [argument, setArgument] = useState<number | null>(prefill?.argumentId ?? null);
  const [proponent, setProponent] = useState<number | null>(null);
  const [reasoning, setReasoning] = useState("");
  const [groups, setGroups] = useState<GroupDraft[]>([
    { key: 1, label: "A", kind: "joint", premises: (prefill?.premises ?? []).map((ref) => ({ ref, note: "" })) },
  ]);
  const [sources, setSources] = useState<SourceDraft[]>([]);

  const needed = groups.filter((g) => g.kind !== "context").reduce((n, g) => n + g.premises.length, 0);
  const allRefs = groups.flatMap((g) => g.premises.map((p) => p.ref));
  const selfPremise = !!conclusion && allRefs.includes(conclusion);
  const dupLabels = new Set(groups.map((g) => g.label.trim())).size !== groups.length;
  const problem = !conclusion
    ? "Choose what the step concludes."
    : !reasoning.trim()
      ? "Write the reasoning."
      : needed === 0
        ? "Add at least one premise to a jointly required or “any one of” group."
        : selfPremise
          ? "A premise cannot be the conclusion itself."
          : dupLabels || groups.some((g) => !g.label.trim())
            ? "Give each group its own label."
            : null;

  const save = useMutation({
    mutationFn: () => {
      const c = parseRef(conclusion!);
      return proofApi.createInference(code, {
        conclusion: { kind: c.kind as ConclusionKind, id: c.id },
        argument_id: argument,
        reasoning: reasoning.trim(),
        proponent_id: proponent,
        groups: groups
          .filter((g) => g.premises.length)
          .map((g) => ({
            label: g.label.trim(),
            kind: g.kind,
            premises: g.premises.map((p) => {
              const r = parseRef(p.ref);
              return { kind: r.kind as PremiseKind, id: r.id, ...(p.note.trim() ? { note: p.note.trim() } : {}) };
            }),
          })),
        sources: sourcesBody(sources),
      });
    },
    onSuccess: onDone,
  });

  return (
    <FormShell label="New reasoning step" onSubmit={() => !problem && save.mutate()}>
      <PropertyList labelWidth={96}>
        <Prop label="Concludes">
          <Select size="small" showSearch optionFilterProp="label" aria-label="Conclusion" placeholder="Element, allegation or proposition"
            style={{ width: "100%" }} value={conclusion} onChange={setConclusion} options={conclusionOptions(data)} popupMatchSelectWidth={false} />
        </Prop>
        <Prop label="Argument">
          <Select size="small" allowClear aria-label="Argument" placeholder="Not part of an argument" style={{ width: "100%" }}
            value={argument ?? undefined} onChange={(v?: number) => setArgument(v ?? null)}
            options={data.arguments.map((a) => ({ value: a.id, label: `${a.title} (${a.side_label})` }))} />
        </Prop>
        <Prop label="Put forward by">
          <PartySelect parties={data.parties} value={proponent} onChange={setProponent} />
        </Prop>
        <Prop label="Reasoning">
          <Input.TextArea aria-label="Reasoning" autoSize={{ minRows: 2, maxRows: 8 }} value={reasoning}
            placeholder="Why these premises, taken together, lead to the conclusion" onChange={(e) => setReasoning(e.target.value)} />
        </Prop>
      </PropertyList>
      <h4 className="pfi-sub">Premises</h4>
      <GroupEditor data={data} groups={groups} onChange={setGroups} exclude={new Set(conclusion ? [conclusion] : [])} />
      <h4 className="pfi-sub">Cited sources</h4>
      <SourcesEditor data={data} value={sources} onChange={setSources} />
      <NotAFinding />
      {problem && <p className="an-note pfi-problem">{problem}</p>}
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={!!problem} label="Create step" onCancel={onCancel} />
    </FormShell>
  );
}

/** Edit what a step says and who puts it forward. Revision-checked. */
export function EditInferenceForm({ code, data, step, onDone, onCancel, onReload }: {
  code: string;
  data: PickerData;
  step: InferencePayload;
  onDone: () => void;
  onCancel: () => void;
  onReload: () => void;
}) {
  const [conclusion, setConclusion] = useState<string>(`${step.conclusion.kind}:${step.conclusion.id}`);
  const [argument, setArgument] = useState<number | null>(step.argument?.id ?? null);
  const [proponent, setProponent] = useState<number | null>(step.proponent?.id ?? null);
  const [reasoning, setReasoning] = useState(step.reasoning);
  const save = useMutation({
    mutationFn: () => {
      const c = parseRef(conclusion);
      return proofApi.updateInference(code, step.local_id, {
        revision: step.revision,
        reasoning: reasoning.trim(),
        proponent_id: proponent,
        argument_id: argument,
        ...(conclusion !== `${step.conclusion.kind}:${step.conclusion.id}` ? { conclusion: { kind: c.kind as ConclusionKind, id: c.id } } : {}),
      });
    },
    onSuccess: onDone,
  });
  const opts = conclusionOptions(data);
  const known = opts.some((g) => g.options.some((o) => o.value === conclusion));
  return (
    <FormShell label={`Edit ${step.local_id}`} onSubmit={() => reasoning.trim() && save.mutate()}>
      <PropertyList labelWidth={96}>
        <Prop label="Concludes">
          <Select size="small" showSearch optionFilterProp="label" aria-label="Conclusion" style={{ width: "100%" }} value={conclusion}
            onChange={setConclusion} popupMatchSelectWidth={false}
            options={known ? opts : [{ label: "Current", options: [{ value: conclusion, label: step.conclusion.label }] }, ...opts]} />
        </Prop>
        <Prop label="Argument">
          <Select size="small" allowClear aria-label="Argument" placeholder="Not part of an argument" style={{ width: "100%" }}
            value={argument ?? undefined} onChange={(v?: number) => setArgument(v ?? null)}
            options={data.arguments.map((a) => ({ value: a.id, label: `${a.title} (${a.side_label})` }))} />
        </Prop>
        <Prop label="Put forward by">
          <PartySelect parties={data.parties} value={proponent} onChange={setProponent} />
        </Prop>
        <Prop label="Reasoning">
          <Input.TextArea aria-label="Reasoning" autoSize={{ minRows: 2, maxRows: 8 }} value={reasoning} onChange={(e) => setReasoning(e.target.value)} />
        </Prop>
      </PropertyList>
      <WriteError error={save.error} onReload={onReload} />
      <Buttons saving={save.isPending} disabled={!reasoning.trim()} label="Save" onCancel={onCancel} />
    </FormShell>
  );
}
