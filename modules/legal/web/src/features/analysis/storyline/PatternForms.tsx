import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Radio, Select } from "antd";
import { useState } from "react";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { ChronEvent } from "@caseorg/core-web/features/chronology/types";
import { eventOptionLabel } from "../incidents/MemberForms";
import { isStale, RELATIONS, storylineApi, writeError, type MemberIn, type PatternFields } from "./api";
import { PatternFieldInputs } from "./PatternList";
import type { MemberRelation, PatternDetail, PatternMemberRow } from "./types";

export interface PatternContext {
  code: string;
  events: ChronEvent[];
  incidents: { id: number; local_id: string; label: string }[];
  anchors: { anchor_id: number; label: string; where: string }[];
  /** An in-page link that opens the cited passage in the Source tab. */
  sourceHref: (href: string) => string;
  incidentHref: (localId: string) => string;
  selectedEvent?: number;
  onSelectEvent: (id: number) => void;
  /** Store the server's answer after a write (keeps the revision current). */
  onSaved: (d: PatternDetail | null) => void;
  /** Reload after a conflict. */
  onReload: () => void;
  onDeleted: () => void;
}

export function useWrite<T>(ctx: PatternContext, fn: (v: T) => Promise<PatternDetail | null>, done?: () => void) {
  const { message } = AntApp.useApp();
  return useMutation({
    mutationFn: fn,
    onSuccess: (d) => {
      ctx.onSaved(d);
      done?.();
    },
    onError: (e) => {
      if (isStale(e)) {
        ctx.onReload();
        message.warning(writeError(e));
      }
    },
  });
}

export function EditPattern({ pattern: d, ctx, onClose }: { pattern: PatternDetail; ctx: PatternContext; onClose: () => void }) {
  const [f, setF] = useState<PatternFields>({
    label: d.label,
    proposition: d.proposition,
    criteria: d.criteria,
    rationale: d.rationale,
  });
  const save = useWrite(
    ctx,
    () =>
      storylineApi.updatePattern(ctx.code, d.local_id, {
        ...trimmed(f),
        revision: d.revision,
      }),
    onClose,
  );
  const ok = f.label.trim() && f.proposition.trim();
  return (
    <form
      className="an-form sl-form"
      aria-label="Edit pattern"
      onSubmit={(e) => {
        e.preventDefault();
        if (ok) save.mutate(undefined);
      }}
    >
      <PatternFieldInputs value={f} onChange={setF} />
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <FormButtons saving={save.isPending} disabled={!ok} label="Save" onCancel={onClose} />
    </form>
  );
}

function trimmed(f: PatternFields): PatternFields {
  return {
    label: f.label.trim(),
    proposition: f.proposition.trim(),
    criteria: f.criteria.trim(),
    rationale: f.rationale.trim(),
  };
}

function FormButtons({
  saving,
  disabled,
  label,
  onCancel,
}: {
  saving: boolean;
  disabled?: boolean;
  label: string;
  onCancel: () => void;
}) {
  return (
    <div className="sl-form-buttons">
      <Button size="small" onClick={onCancel}>
        Cancel
      </Button>
      <Button size="small" type="primary" htmlType="submit" loading={saving} disabled={disabled}>
        {label}
      </Button>
    </div>
  );
}

function RelationField({ value, onChange }: { value: MemberRelation; onChange: (v: MemberRelation) => void }) {
  return (
    <Select
      size="small"
      aria-label="Relation to the pattern"
      value={value}
      options={RELATIONS}
      onChange={onChange}
    />
  );
}

function AnchorField({ ctx, value, onChange }: { ctx: PatternContext; value?: number; onChange: (v?: number) => void }) {
  return (
    <Select
      size="small"
      allowClear
      showSearch
      optionFilterProp="label"
      aria-label="Cited passage"
      placeholder="Optional"

      value={value}
      onChange={(v?: number) => onChange(v)}
      options={ctx.anchors.map((a) => ({
        value: a.anchor_id,
        label: `${a.label} ${a.where}`,
      }))}
      notFoundContent="No cited passages on this case's events"
    />
  );
}

export function EditMember({
  m,
  ctx,
  onClose,
}: {
  m: PatternMemberRow;
  ctx: PatternContext;
  onClose: () => void;
}) {
  const [relation, setRelation] = useState<MemberRelation>(m.relation);
  const [explanation, setExplanation] = useState(m.explanation);
  const [anchor, setAnchor] = useState<number | undefined>(m.source?.anchor_id);
  const save = useWrite(
    ctx,
    async () => {
      await storylineApi.updateMember(ctx.code, m.id, { relation, explanation: explanation.trim(), anchor_id: anchor ?? null });
      return null; // the member row only: the pattern is reloaded
    },
    onClose,
  );
  return (
    <form
      className="sl-form"
      aria-label="Edit member"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(undefined);
      }}
    >
      <PropertyList labelWidth={84}>
        <Prop label="Relation">
          <RelationField value={relation} onChange={setRelation} />
        </Prop>
        <Prop label="Explanation">
          <Input.TextArea
            aria-label="Explanation"
            autoSize={{ minRows: 2, maxRows: 6 }}
            value={explanation}
            onChange={(e) => setExplanation(e.target.value)}
          />
        </Prop>
        <Prop label="Cited passage">
          <AnchorField ctx={ctx} value={anchor} onChange={setAnchor} />
        </Prop>
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <FormButtons saving={save.isPending} label="Save" onCancel={onClose} />
    </form>
  );
}

export function MemberForm({ pattern, ctx, onClose }: { pattern: PatternDetail; ctx: PatternContext; onClose: () => void }) {
  const [kind, setKind] = useState<"event" | "incident">("event");
  const [eventId, setEventId] = useState<number>();
  const [incident, setIncident] = useState<string>();
  const [relation, setRelation] = useState<MemberRelation>("candidate");
  const [explanation, setExplanation] = useState("");
  const [anchor, setAnchor] = useState<number>();
  const usedEvents = new Set(pattern.members.flatMap((m) => (m.target.kind === "event" ? [m.target.id] : [])));
  const usedIncidents = new Set(pattern.members.flatMap((m) => (m.target.kind === "incident" ? [m.target.local_id] : [])));
  const target = kind === "event" ? eventId : incident;
  const save = useWrite(
    ctx,
    async () => {
      const body: MemberIn = {
        relation,
        explanation: explanation.trim(),
        ...(anchor ? { anchor_id: anchor } : {}),
        ...(kind === "event" ? { event_id: eventId } : { incident }),
      };
      await storylineApi.addMember(ctx.code, pattern.local_id, body);
      return null; // the member row only: the pattern is reloaded
    },
    onClose,
  );
  return (
    <form
      className="an-form sl-form"
      aria-label="Add member"
      onSubmit={(e) => {
        e.preventDefault();
        if (target) save.mutate(undefined);
      }}
    >
      <PropertyList labelWidth={84}>
        <Prop label="Kind">
          <Radio.Group
            aria-label="Member kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as "event" | "incident")}
            options={[
              { value: "event", label: "Event" },
              { value: "incident", label: "Incident" },
            ]}
          />
        </Prop>
        <Prop label={kind === "event" ? "Event" : "Incident"}>
          {kind === "event" ? (
            <Select
              size="small"
              showSearch
              allowClear
              optionFilterProp="label"
              aria-label="Event to add"
              placeholder="Choose an event"

              value={eventId}
              onChange={(v?: number) => setEventId(v)}
              options={ctx.events.filter((e) => !usedEvents.has(e.id)).map((e) => ({ value: e.id, label: eventOptionLabel(e) }))}
            />
          ) : (
            <Select
              size="small"
              showSearch
              allowClear
              optionFilterProp="label"
              aria-label="Incident to add"
              placeholder="Choose an incident"

              value={incident}
              onChange={(v?: string) => setIncident(v)}
              options={ctx.incidents
                .filter((i) => !usedIncidents.has(i.local_id))
                .map((i) => ({
                  value: i.local_id,
                  label: `${i.local_id} · ${i.label}`,
                }))}
            />
          )}
        </Prop>
        <Prop label="Relation">
          <RelationField value={relation} onChange={setRelation} />
        </Prop>
        <Prop label="Explanation">
          <Input.TextArea
            aria-label="Explanation"
            placeholder="Why it fits, or does not fit, the criteria"
            autoSize={{ minRows: 2, maxRows: 6 }}
            value={explanation}
            onChange={(e) => setExplanation(e.target.value)}
          />
        </Prop>
        <Prop label="Cited passage">
          <AnchorField ctx={ctx} value={anchor} onChange={setAnchor} />
        </Prop>
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <FormButtons saving={save.isPending} disabled={!target} label="Add" onCancel={onClose} />
    </form>
  );
}
