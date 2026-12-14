import { useMutation } from "@tanstack/react-query";
import { Input, Radio, Select } from "antd";
import { useState } from "react";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { InferencePayload } from "../types";
import { CHALLENGE_KINDS, groupKindLabel, proofApi, type ChallengeKind, type ChallengePayload, type ChallengerKind, type PickerData } from "../mutations";
import { Buttons, FormShell, NotAFinding, parseRef, PartySelect, RefPicker, sourcesBody, SourcesEditor, WriteError, type SourceDraft } from "./common";

export interface ChallengePrefill {
  kind?: ChallengeKind;
  premiseId?: number;
  /** Challenger as a node id: "argument:2", "prop:12", "use:30", "inference:4". */
  by?: string;
}

/** Record that someone disputes a step, one of its premises or its conclusion. Never changes the step or evidence. */
export function ChallengeForm({ code, data, target, prefill, onDone, onCancel }: {
  code: string;
  data: PickerData;
  target: InferencePayload;
  prefill?: ChallengePrefill;
  onDone: (c: ChallengePayload) => void;
  onCancel: () => void;
}) {
  const [kind, setKind] = useState<ChallengeKind>(prefill?.kind ?? (prefill?.premiseId ? "contrary_premise" : "undercutting"));
  const [premise, setPremise] = useState<number | undefined>(prefill?.premiseId);
  const [by, setBy] = useState<string | undefined>(prefill?.by);
  const [proponent, setProponent] = useState<number | null>(null);
  const [reasoning, setReasoning] = useState("");
  const [sources, setSources] = useState<SourceDraft[]>([]);
  const needsPremise = CHALLENGE_KINDS.find((k) => k.value === kind)?.premise ?? false;
  const premises = target.groups.flatMap((g) =>
    g.premises.map((p) => ({ value: p.id, label: `Group ${g.label} (${groupKindLabel(g.kind)}) · ${p.label}` })),
  );
  const problem = needsPremise && !premise ? "Choose the premise this challenge disputes." : !reasoning.trim() ? "Write why it is challenged." : null;

  const save = useMutation({
    mutationFn: () => {
      const b = by ? parseRef(by) : null;
      return proofApi.createChallenge(code, {
        target: target.local_id,
        target_premise_id: needsPremise ? premise : null,
        kind,
        by: b ? { kind: b.kind as ChallengerKind, id: b.id } : null,
        reasoning: reasoning.trim(),
        proponent_id: proponent,
        sources: sourcesBody(sources),
      });
    },
    onSuccess: onDone,
  });

  return (
    <FormShell label={`Challenge ${target.local_id}`} onSubmit={() => !problem && save.mutate()}>
      <PropertyList labelWidth={96}>
        <Prop label="Kind">
          <Radio.Group aria-label="Kind of challenge" value={kind} onChange={(e) => setKind(e.target.value)} className="pfi-kinds">
            {CHALLENGE_KINDS.map((k) => (
              <Radio key={k.value} value={k.value}>
                <span className="pfi-kind-label">{k.label}</span>
                <span className="pfi-kind-help">{k.help}</span>
              </Radio>
            ))}
          </Radio.Group>
        </Prop>
        {needsPremise && (
          <Prop label="Premise">
            <Select size="small" aria-label="Disputed premise" placeholder="Choose a premise of this step" style={{ width: "100%" }}
              value={premise} onChange={setPremise} options={premises} popupMatchSelectWidth={false} />
          </Prop>
        )}
        <Prop label="Raised by">
          <RefPicker data={data} kinds={["argument", "prop", "use", "inference"]} exclude={new Set([`inference:${target.id}`])}
            value={by} onChange={setBy} label="Challenger" placeholder="Argument, proposition, evidence use or step (optional)" />
        </Prop>
        <Prop label="Put forward by">
          <PartySelect parties={data.parties} value={proponent} onChange={setProponent} none="My working note (no party)" />
        </Prop>
        <Prop label="Reasoning">
          <Input.TextArea aria-label="Reasoning" autoSize={{ minRows: 2, maxRows: 8 }} value={reasoning}
            placeholder="What is disputed and why" onChange={(e) => setReasoning(e.target.value)} />
        </Prop>
      </PropertyList>
      <h4 className="pfi-sub">Cited sources</h4>
      <SourcesEditor data={data} value={sources} onChange={setSources} />
      <NotAFinding>
        Saved as “proposed”. A challenge records that someone disputes this step. It does not change the step, its review state
        or any evidence, and it does not decide the claim; steps that rely on it are flagged for review.
      </NotAFinding>
      {problem && <p className="an-note pfi-problem">{problem}</p>}
      <WriteError error={save.error} />
      <Buttons saving={save.isPending} disabled={!!problem} label="Record challenge" onCancel={onCancel} />
    </FormShell>
  );
}
