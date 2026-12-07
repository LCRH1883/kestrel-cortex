import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Select } from "antd";
import { useState } from "react";
import type { ParagraphRef, ProceedingParty, Stance } from "@caseorg/api-client/api";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { STANCE_TEXT } from "../../claims/ui";
import {
  analysisApi,
  DISPUTE_OPTIONS,
  REVIEW_OPTIONS,
  ROLE_OPTIONS,
  type DisputeState,
  type ElementRow,
  type LinkRole,
  type PropositionSummary,
  type ReviewStatus,
} from "../api";

const partyOptions = (parties: ProceedingParty[]) =>
  parties.map((p) => ({ value: p.id, label: `${p.short_name || p.name} (${p.role_label})` }));

function useInvalidate(code: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["matrix", code] });
    qc.invalidateQueries({ queryKey: ["propositions", code] });
    qc.invalidateQueries({ queryKey: ["proposition", code] });
  };
}

function FormButtons({ saving, disabled, onSave, onCancel, label }: {
  saving: boolean; disabled?: boolean; onSave: () => void; onCancel: () => void; label: string;
}) {
  return (
    <div className="row-end" style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 8 }}>
      <Button size="small" onClick={onCancel}>
        Cancel
      </Button>
      <Button size="small" type="primary" loading={saving} disabled={disabled} onClick={onSave}>
        {label}
      </Button>
    </div>
  );
}

/** Add or edit a legal element. Elements are the user's checklist, not shipped law. */
export function ElementForm({
  code,
  claim,
  element,
  parentId,
  parties,
  onDone,
}: {
  code: string;
  claim: string;
  element?: ElementRow;
  parentId?: number | null;
  parties: ProceedingParty[];
  onDone: () => void;
}) {
  const { message } = AntApp.useApp();
  const invalidate = useInvalidate(code);
  const [label, setLabel] = useState(element?.label ?? "");
  const [description, setDescription] = useState(element?.description ?? "");
  const [jurisdiction, setJurisdiction] = useState(element?.jurisdiction ?? "BC");
  const [stage, setStage] = useState(element?.stage ?? "");
  const [burden, setBurden] = useState<number | null>(element?.burden_party?.id ?? null);
  const [review, setReview] = useState<ReviewStatus>(element?.review_status ?? "proposed");
  const [source, setSource] = useState(element?.template_source ?? "");
  const save = useMutation({
    mutationFn: () => {
      const body = {
        label, description, jurisdiction, stage, burden_party_id: burden, review_status: review, template_source: source,
      };
      return element
        ? analysisApi.updateElement(code, element.id, { ...body, revision: element.revision })
        : analysisApi.createElement(code, claim, { ...body, parent_id: parentId ?? null });
    },
    onSuccess: () => {
      invalidate();
      message.success(element ? "Element saved" : "Element added");
      onDone();
    },
  });
  return (
    <div className="an-form">
      <PropertyList labelWidth={92}>
        <Prop label="Element">
          <Input size="small" aria-label="Element" value={label} onChange={(e) => setLabel(e.target.value)} autoFocus />
        </Prop>
        <Prop label="What it asks">
          <Input.TextArea aria-label="Description" autoSize={{ minRows: 2, maxRows: 6 }} value={description}
            onChange={(e) => setDescription(e.target.value)} />
        </Prop>
        <Prop label="Jurisdiction">
          <Input size="small" aria-label="Jurisdiction" value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value)} />
        </Prop>
        <Prop label="Stage">
          <Input size="small" aria-label="Stage" value={stage} placeholder="e.g. trial, summary trial"
            onChange={(e) => setStage(e.target.value)} />
        </Prop>
        <Prop label="Burden">
          <Select size="small" aria-label="Burden" allowClear placeholder="Not yet reviewed" value={burden ?? undefined}
            onChange={(v) => setBurden(v ?? null)} options={partyOptions(parties)} style={{ width: "100%" }} />
        </Prop>
        <Prop label="Review">
          <Select size="small" aria-label="Review" value={review} onChange={setReview} options={REVIEW_OPTIONS}
            style={{ width: "100%" }} />
        </Prop>
        <Prop label="Source">
          <Input size="small" aria-label="Checklist source" value={source} placeholder="Where this checklist came from"
            onChange={(e) => setSource(e.target.value)} />
        </Prop>
      </PropertyList>
      <p className="an-note">Mark it reviewed only after checking current law for this proceeding and stage.</p>
      {save.isError && <Alert type="error" showIcon title={(save.error as Error).message} />}
      <FormButtons saving={save.isPending} disabled={!label.trim()} onSave={() => save.mutate()} onCancel={onDone}
        label={element ? "Save" : "Add element"} />
    </div>
  );
}

/** Add or edit a factual proposition. A new one is linked to the allegation or to one element. */
export function PropositionForm({
  code,
  claim,
  elements,
  parties,
  proposition,
  defaultElementId,
  onDone,
}: {
  code: string;
  claim: string;
  elements: ElementRow[];
  parties: ProceedingParty[];
  proposition?: PropositionSummary;
  defaultElementId?: number | null;
  onDone: (localId?: string) => void;
}) {
  const { message } = AntApp.useApp();
  const invalidate = useInvalidate(code);
  const [text, setText] = useState(proposition?.text ?? "");
  const [original, setOriginal] = useState(proposition?.original_text ?? "");
  const [by, setBy] = useState<number | null>(proposition?.advanced_by?.id ?? null);
  const [dispute, setDispute] = useState<DisputeState>(proposition?.dispute_state ?? "unknown");
  const [review, setReview] = useState<ReviewStatus>(proposition?.review_status ?? "proposed");
  const [notes, setNotes] = useState(proposition?.notes ?? "");
  const [elementId, setElementId] = useState<number | null>(defaultElementId ?? null);
  const [role, setRole] = useState<LinkRole>("supports");
  const save = useMutation({
    mutationFn: () => {
      const body = { text, original_text: original, advanced_by_id: by, dispute_state: dispute, review_status: review, notes };
      return proposition
        ? analysisApi.updateProposition(code, proposition.local_id, { ...body, revision: proposition.revision })
        : analysisApi.createProposition(code, { ...body, link: { claim, element_id: elementId, role } });
    },
    onSuccess: (p) => {
      invalidate();
      message.success(proposition ? "Proposition saved" : `${p.local_id} added`);
      onDone(p.local_id);
    },
  });
  return (
    <div className="an-form">
      <PropertyList labelWidth={92}>
        <Prop label="Proposition">
          <Input.TextArea aria-label="Proposition" autoFocus autoSize={{ minRows: 2, maxRows: 6 }} value={text}
            placeholder="One discrete assertion about what happened or was known" onChange={(e) => setText(e.target.value)} />
        </Prop>
        <Prop label="Original wording">
          <Input.TextArea aria-label="Original wording" autoSize={{ minRows: 1, maxRows: 6 }} value={original}
            placeholder="As pleaded or stated, unchanged" onChange={(e) => setOriginal(e.target.value)} />
        </Prop>
        <Prop label="Asserted by">
          <Select size="small" aria-label="Asserted by" allowClear placeholder="Neutral working proposition"
            value={by ?? undefined} onChange={(v) => setBy(v ?? null)} options={partyOptions(parties)} style={{ width: "100%" }} />
        </Prop>
        <Prop label="Dispute">
          <Select size="small" aria-label="Dispute" value={dispute} onChange={setDispute} options={DISPUTE_OPTIONS}
            style={{ width: "100%" }} />
        </Prop>
        <Prop label="Review">
          <Select size="small" aria-label="Review" value={review} onChange={setReview} options={REVIEW_OPTIONS}
            style={{ width: "100%" }} />
        </Prop>
        {!proposition && (
          <>
            <Prop label="Bears on">
              <Select size="small" aria-label="Bears on" value={elementId ?? 0}
                onChange={(v) => setElementId(v || null)} style={{ width: "100%" }}
                options={[{ value: 0, label: `${claim} as a whole` }, ...elements.map((e) => ({ value: e.id, label: e.label }))]} />
            </Prop>
            <Prop label="Role">
              <Select size="small" aria-label="Role" value={role} onChange={setRole} options={ROLE_OPTIONS}
                style={{ width: "100%" }} />
            </Prop>
          </>
        )}
        <Prop label="Notes">
          <Input.TextArea aria-label="Notes" autoSize={{ minRows: 1, maxRows: 5 }} value={notes}
            onChange={(e) => setNotes(e.target.value)} />
        </Prop>
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={(save.error as Error).message} />}
      <FormButtons saving={save.isPending} disabled={!text.trim()} onSave={() => save.mutate()} onCancel={() => onDone()}
        label={proposition ? "Save" : "Add proposition"} />
    </div>
  );
}

/** Record what one party says about a proposition, and where they say it. */
export function PositionForm({
  code,
  localId,
  parties,
  paragraphs,
  onDone,
}: {
  code: string;
  localId: string;
  parties: ProceedingParty[];
  paragraphs: ParagraphRef[];
  onDone: () => void;
}) {
  const invalidate = useInvalidate(code);
  const [party, setParty] = useState<number | undefined>();
  const [stance, setStance] = useState<Stance>("alleges");
  const [summary, setSummary] = useState("");
  const [paragraph, setParagraph] = useState<number | null>(null);
  const save = useMutation({
    mutationFn: () => analysisApi.addPosition(code, localId, { party_id: party!, stance, summary, paragraph_id: paragraph }),
    onSuccess: () => {
      invalidate();
      onDone();
    },
  });
  return (
    <div className="an-form">
      <PropertyList labelWidth={92}>
        <Prop label="Party">
          <Select size="small" aria-label="Party" value={party} onChange={setParty} options={partyOptions(parties)}
            placeholder="Choose a party" style={{ width: "100%" }} />
        </Prop>
        <Prop label="Stance">
          <Select size="small" aria-label="Stance" value={stance} onChange={setStance} style={{ width: "100%" }}
            options={(Object.keys(STANCE_TEXT) as Stance[]).map((s) => ({ value: s, label: STANCE_TEXT[s].label }))} />
        </Prop>
        <Prop label="Paragraph">
          <Select size="small" aria-label="Paragraph" allowClear placeholder="Not from a pleading" value={paragraph ?? undefined}
            onChange={(v) => setParagraph(v ?? null)} style={{ width: "100%" }}
            options={paragraphs.map((p) => ({ value: p.id, label: `${p.version_title} ¶${p.label}` }))} />
        </Prop>
        <Prop label="Summary">
          <Input.TextArea aria-label="Summary" autoSize={{ minRows: 1, maxRows: 5 }} value={summary}
            onChange={(e) => setSummary(e.target.value)} />
        </Prop>
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={(save.error as Error).message} />}
      <FormButtons saving={save.isPending} disabled={!party} onSave={() => save.mutate()} onCancel={onDone} label="Add position" />
    </div>
  );
}
