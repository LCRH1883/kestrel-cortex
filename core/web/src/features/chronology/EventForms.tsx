import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Checkbox, Form, Input, InputNumber, Modal, Radio, Select } from "antd";
import { useState, type ReactNode } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { shortWhere, shownWords } from "@caseorg/viewers/pdf/cite";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";
import "./chronology.css";
import {
  addAccount,
  CLAIM_ROLES,
  createEvent,
  DATE_QUALIFIERS,
  PRECISIONS,
  RELATIONS,
  toIsoDate,
  type ChronEvent,
  type ClaimRole,
  type DateQualifier,
  type PartyChoice,
  type Precision,
} from "./types";

/** Date input that matches the chosen precision, so a month-precise date never gains a day. */
export function DateField({ precision, value, onChange, label }: {
  precision: Precision;
  value: string;
  onChange: (v: string) => void;
  label: string;
}) {
  if (precision === "unknown") return null;
  if (precision === "year") {
    return (
      <InputNumber
        aria-label={label}
        min={1900}
        max={2200}
        value={value ? Number(value.slice(0, 4)) : null}
        onChange={(v) => onChange(v ? String(v) : "")}
        style={{ width: 100 }}
      />
    );
  }
  return (
    <Input
      aria-label={label}
      type={precision === "month" ? "month" : "date"}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      style={{ width: 140 }}
    />
  );
}

/** Extra date detail: what a range means, a recorded time and zone, and the date as the source words it. */
export interface DateDetail {
  range_meaning: "lasted" | "between";
  time: string;
  timezone: string;
  date_text: string;
  /** On, about, before or after the date; only for a single date. */
  date_qualifier?: DateQualifier;
}

export const EMPTY_DETAIL: DateDetail = { range_meaning: "lasted", time: "", timezone: "", date_text: "" };

const ZONES: string[] = (() => {
  try {
    return (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  } catch {
    return [];
  }
})();

/** Only the fields the server accepts for this precision (a time needs a day; a zone needs a time). */
export function detailPayload(d: DateDetail, precision: Precision, hasEnd: boolean) {
  const time = precision === "day" && d.time ? d.time : null;
  return {
    range_meaning: hasEnd ? d.range_meaning : "lasted",
    time,
    timezone: time ? d.timezone : "",
    date_text: d.date_text.trim(),
    date_qualifier: hasEnd || precision === "unknown" ? "on" : d.date_qualifier ?? "on",
  };
}

function DateDetailFields({ precision, hasEnd, value, onChange, idPrefix }: {
  precision: Precision;
  hasEnd: boolean;
  value: DateDetail;
  onChange: (d: DateDetail) => void;
  idPrefix: string;
}) {
  const set = (patch: Partial<DateDetail>) => onChange({ ...value, ...patch });
  return (
    <>
      {!hasEnd && precision !== "unknown" && (
        <Form.Item label="The date is" extra="Say so when the source gives an approximate or bounding date.">
          <Radio.Group
            aria-label="The date is"
            value={value.date_qualifier ?? "on"}
            onChange={(e) => set({ date_qualifier: e.target.value as DateQualifier })}
            options={DATE_QUALIFIERS}
          />
        </Form.Item>
      )}
      {hasEnd && precision !== "unknown" && (
        <Form.Item label="The range means" extra="An interval is not the same as not knowing the exact date.">
          <Radio.Group
            aria-label="The range means"
            value={value.range_meaning}
            onChange={(e) => set({ range_meaning: e.target.value as DateDetail["range_meaning"] })}
            options={[
              { value: "lasted", label: "It lasted from start to end" },
              { value: "between", label: "Some time between" },
            ]}
          />
        </Form.Item>
      )}
      {precision === "day" && (
        <Form.Item label="Time of day (only if the source records it)">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Input
              aria-label="Time of day"
              type="time"
              value={value.time}
              onChange={(e) => set({ time: e.target.value, ...(e.target.value ? {} : { timezone: "" }) })}
              style={{ width: 120 }}
            />
            <Select
              allowClear
              showSearch
              aria-label="Time zone"
              placeholder="Time zone as recorded"
              disabled={!value.time}
              value={value.timezone || undefined}
              onChange={(v) => set({ timezone: v ?? "" })}
              options={ZONES.map((z) => ({ value: z, label: z }))}
              style={{ minWidth: 200, flex: 1 }}
            />
          </div>
        </Form.Item>
      )}
      <Form.Item label="Date as the source words it (optional)" htmlFor={`${idPrefix}-date-text`}>
        <Input
          id={`${idPrefix}-date-text`}
          value={value.date_text}
          maxLength={200}
          onChange={(e) => set({ date_text: e.target.value })}
          placeholder="Original date or time wording"
        />
      </Form.Item>
    </>
  );
}

function invalidateChronology(qc: ReturnType<typeof useQueryClient>, code: string) {
  qc.invalidateQueries({ queryKey: ["chronology", code] });
  qc.invalidateQueries({ queryKey: ["brief", code] });
}

/** A passage the new event is taken from (chat messages, say): saved with the event as its original record. */
export interface EventSource {
  /** Resolves the passage's anchor id (made on demand, so cancelling the dialog leaves nothing behind). */
  anchor: () => Promise<number>;
  /** Attribution, e.g. "WhatsApp with J. Smith, messages 12–14". */
  sourceText: string;
  /** What the source says. */
  wording: string;
}

/** Starting values, e.g. the date and time of the messages an event is made from. */
export interface EventInitial {
  description?: string;
  precision?: Precision;
  date?: string;
  detail?: Partial<DateDetail>;
}

interface NewEventProps {
  code: string;
  initial?: EventInitial;
  source?: EventSource;
  claims?: ClaimRow[];
  claim?: string;
  /** Called after the event is saved, with the new event. */
  onDone?: (event: ChronEvent) => void;
  /** Shows a Cancel button when given. */
  onCancel?: () => void;
}

/** New event form, inline (right panel) or inside NewEventModal. */
export function NewEventForm({ code, claims, claim, onDone, onCancel, initial, source }: NewEventProps) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [description, setDescription] = useState(initial?.description ?? "");
  const [kind, setKind] = useState<"core" | "context">("core");
  const [precision, setPrecision] = useState<Precision>(initial?.precision ?? "day");
  const [start, setStart] = useState(initial?.date ?? "");
  const [end, setEnd] = useState("");
  const [detail, setDetail] = useState<DateDetail>({ ...EMPTY_DETAIL, ...initial?.detail });
  const [claimId, setClaimId] = useState<string | undefined>(claim);
  const [role, setRole] = useState<ClaimRole>("core");
  const [notes, setNotes] = useState("");

  const save = useMutation({
    mutationFn: async () =>
      createEvent(code, {
        ...(source
          ? { source: { anchor_id: await source.anchor(), source_text: source.sourceText, wording: source.wording.slice(0, 10000) } }
          : {}),
        description,
        kind,
        precision,
        date_start: toIsoDate(start, precision),
        date_end: end ? toIsoDate(end, precision) : null,
        ...detailPayload(detail, precision, !!end),
        ...(claimId ? { claim: claimId, claim_role: role } : {}),
        ...(notes.trim() ? { notes } : {}),
      }),
    onSuccess: (event) => {
      invalidateChronology(qc, code);
      message.success("Event added");
      setDescription("");
      setStart("");
      setEnd("");
      setDetail(EMPTY_DETAIL);
      setNotes("");
      onDone?.(event);
    },
    onError: (e: Error) => message.error(e.message),
  });

  const disabled = !description.trim() || (precision !== "unknown" && !start);

  return (
    <Form layout="vertical" className="u5-form" onFinish={() => !disabled && save.mutate()}>
      <Form.Item label="What happened (neutral description)" required htmlFor="event-description">
        <Input.TextArea id="event-description" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Form.Item>
      <Form.Item label="Kind">
        <Radio.Group
          aria-label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value as "core" | "context")}
          options={[
            { value: "core", label: "Core event" },
            { value: "context", label: "Context" },
          ]}
        />
      </Form.Item>
      <Form.Item
        label="Date precision"
        htmlFor="event-precision"
        extra="Keep the precision the source gives: “October 2024” stays a month."
      >
        <Select id="event-precision" value={precision} onChange={setPrecision} options={PRECISIONS} style={{ width: 140 }} />
      </Form.Item>
      {precision !== "unknown" && (
        <Form.Item label="Date (start of a range)" required>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <DateField precision={precision} value={start} onChange={setStart} label="Start date" />
            <span className="muted">to</span>
            <DateField precision={precision} value={end} onChange={setEnd} label="End date (optional)" />
          </div>
        </Form.Item>
      )}
      <DateDetailFields precision={precision} hasEnd={!!end} value={detail} onChange={setDetail} idPrefix="event" />
      <Form.Item label="Notes (optional)" htmlFor="event-notes">
        <Input.TextArea id="event-notes" rows={2} value={notes} maxLength={20000} onChange={(e) => setNotes(e.target.value)} />
      </Form.Item>
      <Form.Item label="Link to allegation (optional)">
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Select
            allowClear
            showSearch
            aria-label="Allegation"
            placeholder="Allegation"
            value={claimId}
            onChange={setClaimId}
            style={{ minWidth: 160, flex: 1 }}
            optionFilterProp="label"
            options={(claims ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
          <Select
            aria-label="Role in the allegation"
            value={role}
            onChange={setRole}
            options={CLAIM_ROLES}
            style={{ width: 150 }}
            disabled={!claimId}
          />
        </div>
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" disabled={disabled} loading={save.isPending}>
          Add event
        </Button>
        {onCancel && <Button onClick={onCancel}>Cancel</Button>}
      </div>
    </Form>
  );
}

export function NewEventModal({ code, open, onClose, claims, claim, initial, source, title = "New event", children }: {
  code: string;
  open: boolean;
  onClose: () => void;
  claims?: ClaimRow[];
  claim?: string;
  initial?: EventInitial;
  source?: EventSource;
  title?: string;
  /** Shown above the form, e.g. the messages the event is made from. */
  children?: ReactNode;
}) {
  return (
    <Modal title={title} open={open} onCancel={onClose} footer={null} destroyOnHidden>
      {children}
      <NewEventForm
        code={code}
        claims={claims}
        claim={claim}
        initial={initial}
        source={source}
        onDone={onClose}
        onCancel={onClose}
      />
    </Modal>
  );
}

interface AddAccountProps {
  code: string;
  event: ChronEvent;
  parties: PartyChoice[];
  onDone?: () => void;
  onCancel?: () => void;
}

/** Add-an-account form for one event, inline (right panel) or inside AddAccountModal. */
export function AddAccountForm({ code, event, parties, onDone, onCancel }: AddAccountProps) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [relation, setRelation] = useState("later_account");
  const [partyId, setPartyId] = useState<number | undefined>();
  const [sourceText, setSourceText] = useState("");
  const [sameDate, setSameDate] = useState(true);
  const [precision, setPrecision] = useState<Precision>("day");
  const [start, setStart] = useState("");
  const [detail, setDetail] = useState<DateDetail>(EMPTY_DETAIL);
  const [wording, setWording] = useState("");
  const [recordedOn, setRecordedOn] = useState("");
  const [useId, setUseId] = useState<number | undefined>();
  const [thisCaseOnly, setThisCaseOnly] = useState(false);

  // This proceeding's permitted evidence uses (the server re-checks on save).
  const uses = useQuery({
    queryKey: ["uses", code, "all"],
    queryFn: () => api<EvidenceUse[]>(`proceedings/${code}/evidence-uses`),
  });

  const save = useMutation({
    mutationFn: () =>
      addAccount(code, event.id, {
        relation,
        party_id: partyId ?? null,
        source_text: sourceText,
        wording,
        recorded_on: recordedOn || null,
        use_id: useId ?? null,
        this_case_only: thisCaseOnly,
        ...(sameDate
          ? { date_text: detail.date_text.trim() }
          : { precision, date_start: toIsoDate(start, precision), ...detailPayload(detail, precision, false) }),
      }),
    onSuccess: () => {
      invalidateChronology(qc, code);
      message.success("Account added");
      setWording("");
      setSourceText("");
      setUseId(undefined);
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });

  const disabled = !sameDate && precision !== "unknown" && !start;

  return (
    <Form layout="vertical" className="u5-form" onFinish={() => !disabled && save.mutate()}>
      <Form.Item label="This account is" htmlFor="account-relation">
        <Select id="account-relation" value={relation} onChange={setRelation} options={RELATIONS} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item label="Asserted by">
        <PartySelect
          label="Asserted by"
          placeholder="Party or witness"
          value={partyId}
          onChange={(v) => setPartyId(v ?? undefined)}
          parties={parties.map((p) => ({ ...p, role: p.role_code, role_label: p.role }))}
        />
      </Form.Item>
      <Form.Item label="Source (attribution)" htmlFor="account-source">
        <Input id="account-source" value={sourceText} onChange={(e) => setSourceText(e.target.value)} placeholder="Source document and paragraph" />
      </Form.Item>
      <Form.Item label="Date it gives">
        <Checkbox checked={sameDate} onChange={(e) => setSameDate(e.target.checked)}>
          Same as the event (<span className="num">{event.date_label}</span>)
        </Checkbox>
        {!sameDate && (
          <div style={{ display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
            <Select aria-label="Precision" value={precision} onChange={setPrecision} options={PRECISIONS} style={{ width: 110 }} />
            <DateField precision={precision} value={start} onChange={setStart} label="Asserted date" />
          </div>
        )}
      </Form.Item>
      <DateDetailFields
        precision={sameDate ? "unknown" : precision}
        hasEnd={false}
        value={detail}
        onChange={setDetail}
        idPrefix="account"
      />
      <Form.Item label="What it says" htmlFor="account-wording">
        <Input.TextArea id="account-wording" rows={3} value={wording} onChange={(e) => setWording(e.target.value)} />
      </Form.Item>
      <Form.Item label="When this account was given (optional)" htmlFor="account-recorded">
        <Input id="account-recorded" type="date" value={recordedOn} onChange={(e) => setRecordedOn(e.target.value)} style={{ width: 140 }} />
      </Form.Item>
      <Form.Item label="Evidence (optional)" extra="Only passages linked in this proceeding are offered.">
        <Select
          allowClear
          showSearch
          aria-label="Evidence"
          optionFilterProp="label"
          loading={uses.isPending}
          value={useId}
          onChange={setUseId}
          options={(uses.data ?? []).map((u) => ({
            value: u.id,
            label: `${u.label} ${shortWhere(u)} · ${u.target} ${u.direction_label}: ${shownWords(u, 60)}`,
          }))}
        />
      </Form.Item>
      <Form.Item>
        <Checkbox checked={thisCaseOnly} onChange={(e) => setThisCaseOnly(e.target.checked)}>
          Show this account in {code} only (e.g. a pleading in this proceeding)
        </Checkbox>
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" disabled={disabled} loading={save.isPending}>
          Add account
        </Button>
        {onCancel && <Button onClick={onCancel}>Cancel</Button>}
      </div>
    </Form>
  );
}

export function AddAccountModal({ code, event, onClose, parties }: {
  code: string;
  event: ChronEvent | null;
  onClose: () => void;
  parties: PartyChoice[];
}) {
  return (
    <Modal
      title={event ? `Add an account · ${event.date_label}` : "Add an account"}
      open={!!event}
      onCancel={onClose}
      footer={null}
      destroyOnHidden
    >
      {event && <AddAccountForm code={code} event={event} parties={parties} onDone={onClose} onCancel={onClose} />}
    </Modal>
  );
}
