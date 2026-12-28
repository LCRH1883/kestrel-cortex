import { DeleteOutlined, EditOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Popconfirm, Select, Skeleton } from "antd";
import { useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useMenuKit } from "../../claims/menuKit";
import { memberItems } from "./storylineMenus";
import { chronologyEventUrl, claimUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { TextAction } from "../../claims/ui";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { EditMember, EditPattern, MemberForm, useWrite, type PatternContext } from "./PatternForms";
import { countsText, isStale, STATUSES, storylineApi, writeError } from "./api";
import type { PatternDetail, PatternMemberRow, PatternStatus } from "./types";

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
  if (loading) return <div className="u5-pad"><Skeleton active /></div>;
  if (error) return <Alert type="info" showIcon banner title={error} />;
  if (!pattern) return <p className="u5-hint">Choose a pattern to see its criteria and members.</p>;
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
      <ItemHead
        label={<span className="id">{d.local_id}</span>}
        title={d.label}
        status={<StatusChip tone={d.status === "reviewed" ? "ok" : d.status === "under_review" ? "info" : "neutral"}>{d.status_label}</StatusChip>}
      >
        <p className="warn-line sl-notice" role="note">
          <span className="dot warn" aria-hidden />
          <span>{d.notice || "A hypothesis with review criteria; not a finding."}</span>
        </p>
      </ItemHead>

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
                <Select
                  aria-label="Change status"
                  className="sl-status"
                  value={d.status}
                  loading={status.isPending}
                  options={STATUSES}
                  onChange={(v: PatternStatus) => status.mutate(v)}
                />
              </Prop>
              <Prop label="Members">{countsText(d.counts)}</Prop>
              <Prop label="Span">{d.span ? dateText(d.span.date_label) : null}</Prop>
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
          <div className="num sl-date">{dateText(t.date_label) || "Undated"}</div>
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
          <span className={`sl-rel sl-rel--${m.relation}`}>
            {m.relation === "context" ? <span className="chip chip--tag">{m.relation_label}</span>
              : <StatusChip tone={m.relation === "reviewed" ? "ok" : m.relation === "counterexample" ? "warn" : "neutral"}>{m.relation_label}</StatusChip>}
          </span>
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
