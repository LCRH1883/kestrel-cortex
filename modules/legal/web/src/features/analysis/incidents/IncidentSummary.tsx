import { DownOutlined, EditOutlined, FilePdfOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Dropdown, Input, Popconfirm, Select } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { ListRow, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { Dot, TextAction } from "../../claims/ui";
import { memberRowItems, useMenuKit } from "./incidentMenus";
import {
  dateParts,
  incidentApi,
  proponentName,
  SECTIONS,
  writeError,
  type IncidentDetail,
  type IncidentSource,
  type IncidentSummary as IncidentSummaryRow,
  type MemberRow,
  type RelationRow,
  type SectionKey,
} from "./api";
import { MemberRowForm, type FormContext, type RowForm } from "./MemberForms";

interface Props {
  detail: IncidentDetail;
  sections: Record<SectionKey, MemberRow[]>;
  span: string | null;
  incidents: IncidentSummaryRow[];
  ctx: FormContext;
  selectedEvent?: number;
  multiCase: boolean;
  onSelectEvent: (id: number) => void;
  onOpenSource: (s: IncidentSource) => void;
  onReload: () => void;
}

/** Centre body: the chronological incident summary in plain sections (no cards). */
export function IncidentSummaryView(props: Props) {
  const { detail, sections, ctx } = props;
  const memberIds = ctx.memberEventIds;
  const eventLabel = (id: number) => {
    for (const k of SECTIONS) {
      const row = sections[k.key].find((r) => r.event.id === id);
      if (row) return row.event.date_label;
    }
    return `event ${id}`;
  };
  return (
    <div className="inc-summary">
      <SummaryHeader {...props} />

      {SECTIONS.map((s) => (
        <PanelSection key={s.key} title={s.title} count={sections[s.key].length}>
          {sections[s.key].length === 0 ? (
            <p className="an-pad an-none">{s.key === "undated" ? "No undated events." : "None recorded."}</p>
          ) : (
            <>
              {s.key === "after" && <p className="an-pad an-note">{s.hint}</p>}
              {sections[s.key].map((row) => (
                <MemberRowView
                  key={row.membership_id}
                  row={row}
                  ctx={ctx}
                  multiCase={props.multiCase}
                  selected={props.selectedEvent === row.event.id}
                  onSelect={() => props.onSelectEvent(row.event.id)}
                />
              ))}
            </>
          )}
        </PanelSection>
      ))}

      <PanelSection title="Participants" count={detail.participants?.length}>
        {!detail.participants?.length ? (
          <p className="an-pad an-none">{detail.participants ? "No participants recorded on these events." : "Not available."}</p>
        ) : (
          <ul className="inc-plain an-pad">
            {detail.participants.map((p) => (
              <li key={p.party.id}>
                <span className="inc-strong">{p.party.name}</span>{" "}
                <span className="cl-meta">
                  {p.roles.join(", ")} · {p.events.map(eventLabel).join("; ")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Legal issues" count={detail.issues?.length}>
        {!detail.issues?.length ? (
          <p className="an-pad an-none">{detail.issues ? "No allegation in this case is linked to these events." : "Not available."}</p>
        ) : (
          <ul className="inc-plain an-pad">
            {detail.issues.map((c) => (
              <li key={`${c.claim}-${c.role_label}`}>
                <Link className="id" to={`/c/${ctx.code}/claims/${encodeURIComponent(c.claim)}?tab=chronology`}>
                  {c.claim}
                </Link>{" "}
                {c.title} <span className="cl-meta">· {c.role_label} · {c.events.map(eventLabel).join("; ")}</span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Sources" count={detail.sources?.length}>
        {!detail.sources?.length ? (
          <p className="an-pad an-none">{detail.sources ? "No source passage visible in this case." : "Not available."}</p>
        ) : (
          <div className="inc-sources">
            {detail.sources.map((s) => {
              const pages = s.page_start
                ? s.page_end && s.page_end !== s.page_start
                  ? `pp. ${s.page_start}–${s.page_end}`
                  : `p. ${s.page_start}`
                : "";
              return (
                <ListRow
                  key={s.anchor_id}
                  className="inc-source-row"
                  onClick={() => props.onOpenSource(s)}
                  aria-label={`Open ${s.label} ${pages}`}
                  title={
                    <>
                      <FilePdfOutlined aria-hidden /> <span className="id">{s.label}</span> {pages}
                    </>
                  }
                  meta={`${s.accounts} ${s.accounts === 1 ? "account" : "accounts"} · ${s.events.map(eventLabel).join("; ")}`}
                  secondary={s.quote ? <span className="inc-quote">“{s.quote.length > 200 ? `${s.quote.slice(0, 200)}…` : s.quote}”</span> : undefined}
                />
              );
            })}
          </div>
        )}
      </PanelSection>

      <Relations rows={detail.relations} memberIds={memberIds} onSelect={props.onSelectEvent} />
    </div>
  );
}

function SummaryHeader({ detail, span, incidents, ctx, onReload }: Props) {
  const { message } = AntApp.useApp();
  const [editing, setEditing] = useState(false);
  const [label, setLabel] = useState(detail.label);
  const [summary, setSummary] = useState(detail.summary);
  const [parent, setParent] = useState<string | undefined>(detail.parent?.local_id);
  const save = useMutation({
    mutationFn: () =>
      incidentApi.update(ctx.code, ctx.localId, {
        revision: detail.revision,
        label: label.trim(),
        summary: summary.trim(),
        parent: parent ?? null,
      }),
    onSuccess: () => {
      message.success("Incident saved.");
      setEditing(false);
      ctx.onChanged();
    },
  });
  const stale = save.error instanceof ApiError && save.error.status === 409;
  const startEdit = () => {
    setLabel(detail.label);
    setSummary(detail.summary);
    setParent(detail.parent?.local_id);
    save.reset();
    setEditing(true);
  };
  return (
    <div className="inc-head">
      {editing ? (
        <form
          className="inc-edit"
          aria-label="Edit incident"
          onSubmit={(e) => {
            e.preventDefault();
            if (label.trim()) save.mutate();
          }}
        >
          <PropertyList labelWidth={84}>
            <Prop label="Name">
              <Input size="small" aria-label="Incident name" maxLength={300} value={label} onChange={(e) => setLabel(e.target.value)} />
            </Prop>
            <Prop label="Summary">
              <Input.TextArea
                size="small"
                aria-label="Neutral summary"
                autoSize={{ minRows: 2, maxRows: 10 }}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                autoFocus
              />
            </Prop>
            <Prop label="Part of">
              <Select
                size="small"
                allowClear
                aria-label="Parent incident"
                placeholder="None"
                style={{ width: "100%" }}
                value={parent}
                onChange={(v?: string) => setParent(v)}
                options={incidents
                  .filter((i) => i.local_id !== detail.local_id)
                  .map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
              />
            </Prop>
          </PropertyList>
          {save.isError && (
            <Alert
              type={stale ? "warning" : "error"}
              showIcon
              title={writeError(save.error)}
              action={
                stale ? (
                  <Button
                    size="small"
                    onClick={() => {
                      onReload();
                      setEditing(false);
                    }}
                  >
                    Reload
                  </Button>
                ) : undefined
              }
            />
          )}
          <div className="inc-form-buttons">
            <Button size="small" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button size="small" type="primary" htmlType="submit" loading={save.isPending} disabled={!label.trim()}>
              Save
            </Button>
          </div>
        </form>
      ) : (
        <>
          <div className="inc-title-line">
            <h2 className="inc-title">
              <span className="id">{detail.local_id}</span> {detail.label}
            </h2>
            <TextAction icon={<EditOutlined />} onClick={startEdit}>
              Edit
            </TextAction>
          </div>
          <PropertyList labelWidth={84}>
            <Prop label="Span">
              {span ? <span className="num">{span}</span> : <span className="muted">No dated core event yet</span>}
            </Prop>
            <Prop label="Summary">{detail.summary ? <span className="inc-prose">{detail.summary}</span> : null}</Prop>
            {detail.parent && (
              <Prop label="Part of">
                <Link to={`/c/${ctx.code}/analysis/incidents/${encodeURIComponent(detail.parent.local_id)}`}>
                  <span className="id">{detail.parent.local_id}</span> {detail.parent.label}
                </Link>
              </Prop>
            )}
            {detail.children.length > 0 && (
              <Prop label="Parts">
                {detail.children.map((c) => (
                  <div key={c.local_id}>
                    <Link to={`/c/${ctx.code}/analysis/incidents/${encodeURIComponent(c.local_id)}`}>
                      <span className="id">{c.local_id}</span> {c.label}
                    </Link>
                  </div>
                ))}
              </Prop>
            )}
          </PropertyList>
          <p className="an-note an-pad">
            An incident is a grouping of events for review, not an assumed wrong. Roles such as “contributing condition”
            or “aftermath” are labels given here, not findings of cause.
          </p>
        </>
      )}
    </div>
  );
}

const ROW_ACTIONS: { key: RowForm | "remove"; label: string }[] = [
  { key: "role", label: "Change role" },
  { key: "note", label: "Note" },
  { key: "claim", label: "Link to claim" },
  { key: "contributing", label: "Propose contributing event" },
  { key: "alternative", label: "Add alternative explanation" },
  { key: "remove", label: "Remove from incident" },
];

function MemberRowView({
  row,
  ctx,
  multiCase,
  selected,
  onSelect,
}: {
  row: MemberRow;
  ctx: FormContext;
  multiCase: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const { message } = AntApp.useApp();
  const [form, setForm] = useState<RowForm>();
  const [confirmRemove, setConfirmRemove] = useState(false);
  const remove = useMutation({
    mutationFn: () => incidentApi.removeMember(ctx.code, ctx.localId, row.membership_id),
    onSuccess: () => {
      message.success("Removed from the incident. The event itself is kept.");
      ctx.onChanged();
    },
    onError: (e) => message.error(writeError(e)),
  });
  const e = row.event;
  const d = dateParts(e);
  const cases = e.cases ?? [];
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const items = () =>
    memberRowItems(kit, {
      label: d.label,
      text: `${d.label} · ${e.description} (${row.role_label})`,
      actions: ROW_ACTIONS,
      onSelect,
      onAction: (key) => setForm(key as RowForm),
      onRemove: () => remove.mutateAsync(),
    });
  return (
    <div
      className={`inc-member${selected ? " is-selected" : ""}`}
      id={`inc-event-${e.id}`}
      data-event={e.id}
      {...bind(items)}
    >
      {menu}
      <ListRow
        withLinks
        className="inc-row"
        selected={selected}
        onClick={onSelect}
        aria-label={`${row.role_label}: ${d.label}, ${e.description}`}
        title={
          <>
            <span className={`num inc-date${d.uncertain ? " is-uncertain" : ""}`}>{d.label}</span>{" "}
            <span className="inc-desc">{e.description}</span>
          </>
        }
        trailing={
          <Popconfirm
            title="Remove this event from the incident?"
            description="The event itself and its accounts are kept."
            open={confirmRemove}
            onOpenChange={(o) => !o && setConfirmRemove(false)}
            onConfirm={() => remove.mutate()}
            okText="Remove"
          >
            <Dropdown
              trigger={["click"]}
              menu={{
                items: ROW_ACTIONS.map((a) => ({ key: a.key, label: a.label, danger: a.key === "remove" })),
                onClick: ({ key }) => {
                  if (key === "remove") setConfirmRemove(true);
                  else setForm(key as RowForm);
                },
              }}
            >
              <button type="button" className="cl-act inc-actions-btn" aria-label={`Actions for ${d.label}`}>
                Actions <DownOutlined aria-hidden />
              </button>
            </Dropdown>
          </Popconfirm>
        }
        secondary={
          <span className="inc-row-meta">
            <span className="inc-role">{row.role_label}</span>
            {d.notes.map((n) => (
              <span key={n} className="inc-uncertain">
                {n}
              </span>
            ))}
            {d.worded && <span>{d.worded}</span>}
            {(multiCase || cases.length > 1) && cases.length > 0 && <span className="chr-cases">{cases.join(" ")}</span>}
            {e.disputed && (
              <span className="u5-flag">
                <Dot kind="warn" label="Disputed" />
                Disputed
              </span>
            )}
            {e.account_count !== undefined && (
              <span>
                {e.account_count} {e.account_count === 1 ? "account" : "accounts"}
              </span>
            )}
            {row.note && <span className="inc-note">Note: {row.note}</span>}
          </span>
        }
      />
      {form && <MemberRowForm form={form} row={row} ctx={ctx} onClose={() => setForm(undefined)} />}
    </div>
  );
}

function relationEnds(r: RelationRow) {
  if (r.from_event && r.to_event) return { from: r.from_event, to: r.to_event };
  if (r.other && r.event_id !== undefined) {
    const self = { id: r.event_id, description: "", date_label: "" };
    return r.direction === "in" ? { from: r.other, to: self } : { from: self, to: r.other };
  }
  return null;
}

function Relations({ rows, memberIds, onSelect }: { rows?: RelationRow[]; memberIds: Set<number>; onSelect: (id: number) => void }) {
  const list = rows ?? [];
  return (
    <PanelSection title="Relations" count={list.length}>
      {list.length === 0 ? (
        <p className="an-pad an-none">No relationship recorded between these events.</p>
      ) : (
        <ul className="inc-plain an-pad">
          {list.map((r) => {
            const ends = relationEnds(r);
            const state = [
              proponentName(r.proponent) ? `per ${proponentName(r.proponent)}` : "analyst’s working hypothesis",
              r.review_status ?? "proposed",
              r.dispute_state === "disputed" ? "disputed" : null,
            ]
              .filter(Boolean)
              .join(" · ");
            const end = (e: { id: number; description: string; date_label: string }) =>
              memberIds.has(e.id) ? (
                <button type="button" className="cl-act inc-link" onClick={() => onSelect(e.id)}>
                  {e.date_label || `event ${e.id}`}
                </button>
              ) : (
                <span title={e.description}>{e.date_label || `event ${e.id}`} (outside the incident)</span>
              );
            return (
              <li key={r.id} className={`inc-rel${r.review_status === "reviewed" ? "" : " is-proposed"}`}>
                {ends ? (
                  <>
                    {end(ends.from)} <span className="muted">{r.kind_label} →</span> {end(ends.to)}
                  </>
                ) : (
                  r.kind_label
                )}
                <div className="cl-meta">
                  {state}
                  {r.explanation ? ` — ${r.explanation}` : ""}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <p className="an-pad an-note">A relationship is someone’s recorded assertion, not a finding; nothing here is inferred from dates or paths.</p>
    </PanelSection>
  );
}
