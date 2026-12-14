import { DeleteOutlined, EditOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Popconfirm, Segmented, Select, Skeleton } from "antd";
import { useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useMenuKit } from "../../claims/menuKit";
import { memberItems } from "./storylineMenus";
import { chronologyEventUrl, claimUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../claims/ui";
import type { ChronEvent } from "@caseorg/core-web/features/chronology/types";
import { eventOptionLabel } from "../incidents/MemberForms";
import { PatternFieldInputs } from "./FocusPanel";
import { countsText, isStale, RELATIONS, STATUSES, storylineApi, writeError, type MemberIn, type PatternFields } from "./api";
import type { MemberRelation, PatternDetail, PatternMemberRow, PatternStatus } from "./types";

export interface PatternContext {
  code: string;
  events: ChronEvent[];
  incidents: { id: number; local_id: string; label: string }[];
  anchors: { anchor_id: number; label: string; page_start: number | null }[];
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

function useWrite<T>(ctx: PatternContext, fn: (v: T) => Promise<PatternDetail | null>, done?: () => void) {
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

/** Pattern tab: the hypothesis, its criteria and status, and its members with why each fits or does not fit. */
export function PatternPane({
  pattern,
  loading,
  error,
  ctx,
}: {
  pattern?: PatternDetail;
  loading: boolean;
  error?: string;
  ctx: PatternContext;
}) {
  if (loading) return <Skeleton active style={{ padding: 12 }} />;
  if (error) return <Alert type="info" showIcon banner title={error} />;
  if (!pattern) return <p className="u5-hint">Choose a pattern under Patterns to see its criteria and members.</p>;
  return <PatternBody key={pattern.id} pattern={pattern} ctx={ctx} />;
}

function PatternBody({ pattern: d, ctx }: { pattern: PatternDetail; ctx: PatternContext }) {
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [rowForm, setRowForm] = useState<number>();
  const status = useWrite(ctx, (s: PatternStatus) =>
    storylineApi.updatePattern(ctx.code, d.local_id, {
      status: s,
      revision: d.revision,
    }),
  );
  const remove = useWrite(
    ctx,
    async () => {
      await storylineApi.deletePattern(ctx.code, d.local_id);
      return null;
    },
    ctx.onDeleted,
  );

  return (
    <div className="sl-pattern">
      <div className="an-pad">
        <div className="an-title">
          <span className="id">{d.local_id}</span> · {d.label}
        </div>
        <p className="warn-line sl-notice" role="note">
          <span className="dot warn" aria-hidden />
          <span>{d.notice || "A hypothesis with review criteria; not a finding."}</span>
        </p>
      </div>

      <PanelSection
        title="Hypothesis"
        extra={
          !editing && (
            <Button size="small" type="text" icon={<EditOutlined aria-hidden />} onClick={() => setEditing(true)}>
              Edit
            </Button>
          )
        }
      >
        {editing ? (
          <EditPattern pattern={d} ctx={ctx} onClose={() => setEditing(false)} />
        ) : (
          <div className="an-pad">
            <PropertyList labelWidth={96}>
              <Prop label="Proposition">{d.proposition || null}</Prop>
              <Prop label="Criteria">{d.criteria ? <span className="sl-pre">{d.criteria}</span> : null}</Prop>
              <Prop label="Rationale">{d.rationale ? <span className="sl-pre">{d.rationale}</span> : null}</Prop>
              <Prop label="Status">
                <span className="sl-status">
                  <span>{d.status_label}</span>
                  <Select
                    size="small"
                    aria-label="Change status"
                    style={{ width: 150 }}
                    value={d.status}
                    loading={status.isPending}
                    options={STATUSES}
                    onChange={(v: PatternStatus) => status.mutate(v)}
                  />
                </span>
              </Prop>
              <Prop label="Members">{countsText(d.counts)}</Prop>
              <Prop label="Span">{d.span?.date_label ?? null}</Prop>
              <Prop label="Source origins">
                {d.source_origins === 1 ? "1 distinct origin" : `${d.source_origins} distinct origins`} among cited passages
              </Prop>
              {d.claim && (
                <Prop label="Allegation">
                  <RefLink to={claimUrl(ctx.code, d.claim)}>
                    <span className="id">{d.claim}</span>
                  </RefLink>
                </Prop>
              )}
              {d.proponent && <Prop label="Proposed by">{d.proponent.name}</Prop>}
            </PropertyList>
            {status.isError && !isStale(status.error) && <Alert type="error" showIcon title={writeError(status.error)} />}
          </div>
        )}
      </PanelSection>

      <PanelSection
        title="Members"
        count={d.members.length}
        extra={
          !adding && (
            <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} onClick={() => setAdding(true)}>
              Add member
            </Button>
          )
        }
      >
        {adding && <MemberForm pattern={d} ctx={ctx} onClose={() => setAdding(false)} />}
        {d.members.length === 0 ? (
          <p className="an-pad an-note">No members yet. Add candidate instances, counterexamples and context.</p>
        ) : (
          <div className="mp-table sl-members">
            <table aria-label={`Members of ${d.local_id}`}>
              <colgroup>
                <col style={{ width: "40%" }} />
                <col style={{ width: 92 }} />
                <col />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">Member</th>
                  <th scope="col">Relation</th>
                  <th scope="col">Why</th>
                </tr>
              </thead>
              <tbody>
                {d.members.map((m) => (
                  <MemberRows
                    key={m.id}
                    m={m}
                    ctx={ctx}
                    editing={rowForm === m.id}
                    onEdit={() => setRowForm(m.id)}
                    onClose={() => setRowForm(undefined)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </PanelSection>

      <div className="an-pad sl-danger">
        <Popconfirm
          title={`Delete ${d.local_id}?`}
          description="The hypothesis and its member list are removed. Events, incidents and sources are untouched."
          okText="Delete"
          okButtonProps={{ danger: true }}
          onConfirm={() => remove.mutate(undefined)}
        >
          <Button size="small" danger type="text" icon={<DeleteOutlined aria-hidden />} loading={remove.isPending}>
            Delete pattern
          </Button>
        </Popconfirm>
        {remove.isError && !isStale(remove.error) && <Alert type="error" showIcon title={writeError(remove.error)} />}
      </div>
    </div>
  );
}

function MemberRows({
  m,
  ctx,
  editing,
  onEdit,
  onClose,
}: {
  m: PatternMemberRow;
  ctx: PatternContext;
  editing: boolean;
  onEdit: () => void;
  onClose: () => void;
}) {
  const remove = useWrite(ctx, () => storylineApi.removeMember(ctx.code, m.id));
  const t = m.target;
  const eventId = t.kind === "event" ? t.id : undefined;
  const select = () => eventId && ctx.onSelectEvent(eventId);
  const selected = !!eventId && eventId === ctx.selectedEvent;
  const counter = m.relation === "counterexample";
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const rowMenu = bind(() =>
    memberItems(kit, ctx.code, m, {
      onSelect: eventId ? select : undefined,
      incidentHref: ctx.incidentHref,
      sourceHref: m.source ? ctx.sourceHref(m.source.href) : undefined,
      onEdit,
      onRemove: () => remove.mutateAsync(undefined),
      go: navigate,
    }),
  );
  return (
    <>
      <tr
        onContextMenu={rowMenu.onContextMenu}
        className={[selected ? "mp-sel" : "", counter ? "sl-tr-counter" : ""].join(" ").trim() || undefined}
        aria-selected={selected}
        tabIndex={eventId ? 0 : undefined}
        onClick={select}
        onKeyDown={(e: KeyboardEvent<HTMLTableRowElement>) => {
          rowMenu.onKeyDown(e);
          if (e.defaultPrevented) return;
          if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            select();
          }
        }}
        data-member={m.id}
      >
        <td>
          {menu}
          <div className="num sl-date">{t.date_label || "Undated"}</div>
          {t.kind === "event" ? (
            <RefLink to={chronologyEventUrl(ctx.code, t.id)}>{t.description}</RefLink>
          ) : (
            <>
              <RefLink to={ctx.incidentHref(t.local_id)}>
                <span className="id">{t.local_id}</span>
              </RefLink>{" "}
              {t.label}
            </>
          )}
          <div className="cl-meta">{t.kind === "event" ? "Event" : "Incident"}</div>
        </td>
        <td>
          <span className={`sl-rel sl-rel--${m.relation}`}>{m.relation_label}</span>
        </td>
        <td>
          {m.explanation ? (
            <span className="sl-pre">{m.explanation}</span>
          ) : (
            <span className="an-none">No explanation recorded</span>
          )}
          {m.source && (
            <div onClick={(e) => e.stopPropagation()}>
              <RefLink to={ctx.sourceHref(m.source.href)} title="Open the cited passage in the Source tab">
                {m.source.label}
              </RefLink>
            </div>
          )}
          <div className="sl-row-acts" onClick={(e) => e.stopPropagation()}>
            <TextAction onClick={onEdit}>Edit</TextAction>
            <Popconfirm
              title="Remove this member?"
              description="Only its place in the pattern is removed; the record itself is untouched."
              okText="Remove"
              onConfirm={() => remove.mutate(undefined)}
            >
              <TextAction onClick={() => undefined}>{remove.isPending ? "Removing…" : "Remove"}</TextAction>
            </Popconfirm>
          </div>
          {remove.isError && !isStale(remove.error) && <Alert type="error" showIcon title={writeError(remove.error)} />}
        </td>
      </tr>
      {editing && (
        <tr className="sl-tr-form">
          <td colSpan={3}>
            <EditMember m={m} ctx={ctx} onClose={onClose} />
          </td>
        </tr>
      )}
    </>
  );
}

function EditPattern({ pattern: d, ctx, onClose }: { pattern: PatternDetail; ctx: PatternContext; onClose: () => void }) {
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
      style={{ width: 200 }}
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
      style={{ width: "100%" }}
      value={value}
      onChange={(v?: number) => onChange(v)}
      options={ctx.anchors.map((a) => ({
        value: a.anchor_id,
        label: `${a.label}${a.page_start ? ` p.${a.page_start}` : ""}`,
      }))}
      notFoundContent="No cited passages on this case's events"
    />
  );
}

function EditMember({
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

function MemberForm({ pattern, ctx, onClose }: { pattern: PatternDetail; ctx: PatternContext; onClose: () => void }) {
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
          <Segmented
            size="small"
            aria-label="Member kind"
            value={kind}
            onChange={(v) => setKind(v as "event" | "incident")}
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
              style={{ width: "100%" }}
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
              style={{ width: "100%" }}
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
