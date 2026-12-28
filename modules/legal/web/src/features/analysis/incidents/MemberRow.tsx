import { EllipsisOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { App as AntApp, Button, Dropdown, Popconfirm } from "antd";
import { useState } from "react";
import { ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { dateParts, incidentApi, writeError, type MemberRow } from "./api";
import { memberRowItems, useMenuKit } from "./incidentMenus";
import { MemberRowForm, type FormContext, type RowForm } from "./MemberForms";

const ROW_ACTIONS: { key: RowForm | "remove"; label: string }[] = [
  { key: "role", label: "Change role" },
  { key: "note", label: "Note" },
  { key: "claim", label: "Link to claim" },
  { key: "contributing", label: "Propose contributing event" },
  { key: "alternative", label: "Add alternative explanation" },
  { key: "remove", label: "Remove from incident" },
];

/** One event of the incident: date, what happened, its role and state, and a ⋯ menu. */
export function MemberRowView({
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
            <span className={`num inc-date${d.uncertain ? " is-uncertain" : ""}`}>{d.label}</span>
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
              <Button type="text" size="small" className="inc-actions-btn" icon={<EllipsisOutlined />} aria-label={`Actions for ${d.label}`} />
            </Dropdown>
          </Popconfirm>
        }
        secondary={
          <span className="inc-row-meta">
            <StatusChip tone={row.role === "core" ? "info" : "neutral"}>{row.role_label}</StatusChip>
            {e.disputed && <StatusChip tone="warn">Disputed</StatusChip>}
            {d.notes.map((n) => (
              <span key={n} className="inc-uncertain">
                {n}
              </span>
            ))}
            {d.worded && <span>{d.worded}</span>}
            {(multiCase || cases.length > 1) && cases.length > 0 && <span className="chr-cases">{cases.join(" ")}</span>}
            {e.account_count !== undefined && (
              <span>
                {e.account_count === 0 ? "No accounts yet" : `${e.account_count} ${e.account_count === 1 ? "account" : "accounts"}`}
              </span>
            )}
            {row.note && <span className="inc-note">{row.note}</span>}
          </span>
        }
      />
      {form && <MemberRowForm form={form} row={row} ctx={ctx} onClose={() => setForm(undefined)} />}
    </div>
  );
}
