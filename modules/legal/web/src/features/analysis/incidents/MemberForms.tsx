import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Input, Select } from "antd";
import { useState, type ReactNode } from "react";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { CLAIM_ROLES, type ChronEvent, type ClaimRole } from "@caseorg/core-web/features/chronology/types";
import { ApiError } from "@caseorg/api-client/api";
import { incidentApi, ROLE_OPTIONS, writeError, type ClaimOption, type IncidentRole, type MemberRow } from "./api";

/** What the forms need to know about the case (loaded once by the page). */
export interface FormContext {
  code: string;
  localId: string;
  /** Visible events of this proceeding (the chronology), for pickers. */
  events: ChronEvent[];
  parties: { id: number; name: string; role: string }[];
  claims: ClaimOption[];
  /** Source passages worth offering as optional support. */
  anchors: { anchor_id: number; label: string; page_start: number | null }[];
  memberEventIds: Set<number>;
  onChanged: () => void;
}

export type RowForm = "role" | "note" | "claim" | "contributing" | "alternative";

function Buttons({ saving, disabled, label, onCancel }: { saving: boolean; disabled?: boolean; label: string; onCancel: () => void }) {
  return (
    <div className="inc-form-buttons">
      <Button size="small" onClick={onCancel}>
        Cancel
      </Button>
      <Button size="small" type="primary" htmlType="submit" loading={saving} disabled={disabled}>
        {label}
      </Button>
    </div>
  );
}

function FormShell({ label, onSubmit, children }: { label: string; onSubmit: () => void; children: ReactNode }) {
  return (
    <form
      className="inc-row-form"
      aria-label={label}
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      {children}
    </form>
  );
}

export const eventOptionLabel = (e: { date_label: string; description: string }) =>
  `${e.date_label} · ${e.description.length > 110 ? `${e.description.slice(0, 110)}…` : e.description}`;

export function EventPicker({
  events,
  exclude,
  value,
  onChange,
  label,
}: {
  events: ChronEvent[];
  exclude: Set<number>;
  value?: number;
  onChange: (v?: number) => void;
  label: string;
}) {
  return (
    <Select
      size="small"
      showSearch
      allowClear
      optionFilterProp="label"
      aria-label={label}
      placeholder="Choose an event"
      style={{ width: "100%" }}
      value={value}
      onChange={(v?: number) => onChange(v)}
      options={events.filter((e) => !exclude.has(e.id)).map((e) => ({ value: e.id, label: eventOptionLabel(e) }))}
    />
  );
}

/** One open form under a member row. */
export function MemberRowForm({ form, row, ctx, onClose }: { form: RowForm; row: MemberRow; ctx: FormContext; onClose: () => void }) {
  if (form === "role" || form === "note") return <MembershipForm field={form} row={row} ctx={ctx} onClose={onClose} />;
  if (form === "claim") return <LinkClaimForm row={row} ctx={ctx} onClose={onClose} />;
  return <RelationForm kind={form} row={row} ctx={ctx} onClose={onClose} />;
}

function MembershipForm({ field, row, ctx, onClose }: { field: "role" | "note"; row: MemberRow; ctx: FormContext; onClose: () => void }) {
  const [role, setRole] = useState<IncidentRole>(row.role);
  const [note, setNote] = useState(row.note);
  const save = useMutation({
    mutationFn: () =>
      incidentApi.updateMember(ctx.code, ctx.localId, row.membership_id, field === "role" ? { role } : { note: note.trim() }),
    onSuccess: () => {
      ctx.onChanged();
      onClose();
    },
  });
  return (
    <FormShell label={field === "role" ? "Change role" : "Note"} onSubmit={() => save.mutate()}>
      <PropertyList labelWidth={84}>
        {field === "role" ? (
          <Prop label="Role">
            <Select
              size="small"
              aria-label="Role in this incident"
              style={{ width: 240 }}
              value={role}
              onChange={(v: IncidentRole) => setRole(v)}
              options={ROLE_OPTIONS}
            />
          </Prop>
        ) : (
          <Prop label="Note">
            <Input size="small" aria-label="Note" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} autoFocus />
          </Prop>
        )}
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <Buttons saving={save.isPending} label="Save" onCancel={onClose} />
    </FormShell>
  );
}

function LinkClaimForm({ row, ctx, onClose }: { row: MemberRow; ctx: FormContext; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const [claim, setClaim] = useState<string>();
  const [role, setRole] = useState<ClaimRole>("core");
  const save = useMutation({
    mutationFn: () => incidentApi.linkClaim(ctx.code, row.event.id, claim!, role),
    onSuccess: () => {
      message.success(`Event linked to ${claim}.`);
      ctx.onChanged();
      onClose();
    },
  });
  return (
    <FormShell label="Link to claim" onSubmit={() => claim && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Allegation">
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            aria-label="Allegation"
            placeholder="Choose an allegation"
            style={{ width: "100%" }}
            value={claim}
            onChange={(v: string) => setClaim(v)}
            options={ctx.claims.map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
        </Prop>
        <Prop label="Role">
          <Select
            size="small"
            aria-label="Role in the allegation"
            style={{ width: 200 }}
            value={role}
            onChange={(v: ClaimRole) => setRole(v)}
            options={CLAIM_ROLES}
          />
        </Prop>
      </PropertyList>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <Buttons saving={save.isPending} disabled={!claim} label="Link" onCancel={onClose} />
    </FormShell>
  );
}

/**
 * Propose contributing event (adds the chosen event as a contributing member and, optionally, records a
 * "contributed to" relationship) or Add alternative explanation (records "alternative explanation of" from the chosen
 * event to this one). Both relationships are someone's assertion: a proponent is required and the relationship stays
 * proposed until reviewed.
 */
function RelationForm({ kind, row, ctx, onClose }: { kind: "contributing" | "alternative"; row: MemberRow; ctx: FormContext; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const contributing = kind === "contributing";
  const [eventId, setEventId] = useState<number>();
  const [withRelation, setWithRelation] = useState(!contributing);
  const [addMember, setAddMember] = useState(contributing);
  const [proponent, setProponent] = useState<number>();
  const [anchor, setAnchor] = useState<number>();
  const [explanation, setExplanation] = useState("");
  const needsProponent = withRelation;

  const save = useMutation({
    mutationFn: async () => {
      if (!eventId) return;
      const done: string[] = [];
      if (addMember && !ctx.memberEventIds.has(eventId)) {
        try {
          await incidentApi.addMember(ctx.code, ctx.localId, { event_id: eventId, role: contributing ? "contributing" : "competing" });
          done.push(contributing ? "added as a contributing condition" : "added as a competing account");
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 409)) throw e;
        }
      }
      if (withRelation) {
        await incidentApi.createRelation(ctx.code, {
          from_event: eventId,
          to_event: row.event.id,
          kind: contributing ? "contributed_to" : "alternative_explanation",
          proponent_id: proponent ?? null,
          explanation: explanation.trim(),
          sources: anchor ? [{ anchor_id: anchor, direction: "supports" }] : [],
        });
        done.push("relationship recorded as proposed");
      }
      return done;
    },
    onSuccess: (done) => {
      if (done?.length) message.success(`Event ${done.join("; ")}.`);
      ctx.onChanged();
      onClose();
    },
    onError: () => ctx.onChanged(),
  });

  const exclude = new Set([row.event.id]);
  const partyOptions = dedupeParties(ctx.parties);
  return (
    <FormShell label={contributing ? "Propose contributing event" : "Add alternative explanation"} onSubmit={() => save.mutate()}>
      <PropertyList labelWidth={96}>
        <Prop label={contributing ? "Event" : "Explained by"}>
          <EventPicker
            events={ctx.events}
            exclude={exclude}
            value={eventId}
            onChange={setEventId}
            label={contributing ? "Contributing event" : "Alternative explanation event"}
          />
        </Prop>
        {contributing ? (
          <Prop label="Record">
            <div className="inc-checks">
              <Checkbox checked={addMember} onChange={(e) => setAddMember(e.target.checked)}>
                Add it to this incident as a contributing condition
                {eventId && ctx.memberEventIds.has(eventId) ? " (already a member)" : ""}
              </Checkbox>
              <Checkbox checked={withRelation} onChange={(e) => setWithRelation(e.target.checked)}>
                Also record “contributed to” this event
              </Checkbox>
            </div>
          </Prop>
        ) : (
          <Prop label="Also">
            <Checkbox checked={addMember} onChange={(e) => setAddMember(e.target.checked)}>
              Add it to this incident as a competing account
            </Checkbox>
          </Prop>
        )}
        {withRelation && (
          <>
            <Prop label="Put forward by">
              <Select
                size="small"
                showSearch
                optionFilterProp="label"
                aria-label="Put forward by"
                placeholder="Who advances this"
                style={{ width: "100%" }}
                value={proponent}
                onChange={(v: number) => setProponent(v)}
                options={partyOptions}
              />
            </Prop>
            <Prop label="Source">
              <Select
                size="small"
                allowClear
                showSearch
                optionFilterProp="label"
                aria-label="Supporting passage (optional)"
                placeholder="Optional passage"
                style={{ width: "100%" }}
                value={anchor}
                onChange={(v?: number) => setAnchor(v)}
                options={ctx.anchors.map((a) => ({
                  value: a.anchor_id,
                  label: `${a.label}${a.page_start ? ` p. ${a.page_start}` : ""}`,
                }))}
              />
            </Prop>
            <Prop label="Why">
              <Input.TextArea
                size="small"
                aria-label="Explanation"
                autoSize={{ minRows: 1, maxRows: 4 }}
                value={explanation}
                onChange={(e) => setExplanation(e.target.value)}
              />
            </Prop>
          </>
        )}
      </PropertyList>
      {withRelation && (
        <p className="an-note">
          The relationship is recorded as <strong>proposed</strong> and stays proposed until reviewed. It is the named
          party’s assertion, not a finding, and nothing is inferred from the dates.
        </p>
      )}
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <Buttons
        saving={save.isPending}
        disabled={!eventId || (needsProponent && !proponent) || (!withRelation && !addMember)}
        label={contributing ? "Propose" : "Add"}
        onCancel={onClose}
      />
    </FormShell>
  );
}

/** Party choices (a party can appear in several roles; the relationship needs the party once). */
export function dedupeParties(parties: { id: number; name: string; role: string }[]) {
  const seen = new Map<number, string[]>();
  const names = new Map<number, string>();
  for (const p of parties) {
    names.set(p.id, p.name);
    seen.set(p.id, [...(seen.get(p.id) ?? []), p.role]);
  }
  return [...seen.entries()].map(([id, roles]) => ({ value: id, label: `${names.get(id)} (${roles.join(", ")})` }));
}

/** Toolbar "Add event": pick a visible event and its role. */
export function AddEventForm({ ctx, onClose }: { ctx: FormContext; onClose: () => void }) {
  const { message } = AntApp.useApp();
  const [eventId, setEventId] = useState<number>();
  const [role, setRole] = useState<IncidentRole>("core");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => incidentApi.addMember(ctx.code, ctx.localId, { event_id: eventId!, role, note: note.trim() }),
    onSuccess: () => {
      message.success("Event added to the incident.");
      ctx.onChanged();
      onClose();
    },
  });
  return (
    <FormShell label="Add event" onSubmit={() => eventId && save.mutate()}>
      <PropertyList labelWidth={84}>
        <Prop label="Event">
          <EventPicker events={ctx.events} exclude={ctx.memberEventIds} value={eventId} onChange={setEventId} label="Event to add" />
        </Prop>
        <Prop label="Role">
          <Select size="small" aria-label="Role" style={{ width: 240 }} value={role} onChange={(v: IncidentRole) => setRole(v)} options={ROLE_OPTIONS} />
        </Prop>
        <Prop label="Note">
          <Input size="small" aria-label="Note" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
        </Prop>
      </PropertyList>
      <p className="an-note">The event is linked, not copied; it can sit in several incidents in different roles.</p>
      {save.isError && <Alert type="error" showIcon title={writeError(save.error)} />}
      <Buttons saving={save.isPending} disabled={!eventId} label="Add event" onCancel={onClose} />
    </FormShell>
  );
}
