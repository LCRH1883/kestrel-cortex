import { useMemo } from "react";
import type { ColumnsType } from "antd/es/table";
import { FilterPills } from "@caseorg/ui/lists/FilterPills";
import { passes, type FilterField, type FilterRow } from "@caseorg/ui/lists/filterRows";
import { normalizeLayout, type GridColumnDef, type GridLayout } from "@caseorg/ui/lists/gridColumns";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useWidth } from "../register/courtList";
import { fitColumns } from "./fitColumns";
import type { RowState, ScheduleDetail, ScheduleRow } from "./types";
import { dateWords, rowStatus } from "./scheduleWords";

const COLUMNS: GridColumnDef[] = [
  { key: "number", title: "No.", defaultWidth: 72, minWidth: 64 },
  { key: "date", title: "Date", defaultWidth: 116, minWidth: 80 },
  { key: "description", title: "Description", defaultWidth: 290, minWidth: 140, required: true },
  { key: "grounds", title: "Why it is kept back", defaultWidth: 180, minWidth: 120 },
  { key: "status", title: "State", defaultWidth: 170, minWidth: 130 },
  { key: "listed", title: "Date listed", defaultWidth: 100, minWidth: 80, defaultVisible: false },
  { key: "label", title: "EV label", defaultWidth: 90, minWidth: 70, defaultVisible: false },
];

const TONES: Record<RowState | "listed", "ok" | "warn"> = {
  ready: "ok", listed: "ok", description_needed: "warn", claim_changed: "warn",
};

export function RowStatus({ row, approved }: { row: ScheduleRow; approved: boolean }) {
  const s = rowStatus(row, approved);
  return <StatusChip tone={TONES[s.state]}>{s.text}</StatusChip>;
}

const FIELDS: FilterField[] = [
  {
    key: "status", label: "Status", ops: ["any", "none"],
    options: [
      { value: "ready", label: "Ready" },
      { value: "description_needed", label: "Description needed" },
      { value: "claim_changed", label: "Claim changed" },
    ],
  },
];

interface GridState {
  layout: Partial<GridLayout> | null;
  filters: FilterRow[];
}

/** The list's rows: item number, date, description, status (words and an icon), grounds. */
export function PrivilegeGrid({ code, schedule, selectedId, onSelect }: {
  code: string; schedule: ScheduleDetail; selectedId: number | null; onSelect: (id: number) => void;
}) {
  const [saved, setSaved] = useListSetting<GridState>("PrivilegeListRows", { layout: null, filters: [] });
  const [watch, room] = useWidth();
  const defs = useMemo(() => fitColumns(COLUMNS, room, "description", ["grounds"]), [room]);
  const layout = normalizeLayout(defs, saved.layout);
  const rows = schedule.rows.filter((r) => passes((f) => (f === "status" ? [r.state] : []), saved.filters));
  const columns: ColumnsType<ScheduleRow> = [
    { key: "number", title: "No.", dataIndex: "doc_number" },
    { key: "date", title: "Date", dataIndex: "doc_date", render: (d: string | null) => dateWords(d) },
    {
      key: "description", title: "Description", dataIndex: "description",
      render: (d: string) => d || <span className="muted">No description yet</span>,
    },
    {
      key: "status", title: "State",
      render: (_: unknown, r) => <RowStatus row={r} approved={schedule.approved} />,
    },
    { key: "grounds", title: "Why it is kept back", dataIndex: "grounds" },
    { key: "listed", title: "Date listed", dataIndex: "listed_on", render: (d: string | null) => formatDate(d, "") },
    { key: "label", title: "EV label", dataIndex: "label", render: (l: string) => <RefLink to={evidenceUrl(code, l)}><span className="mono">{l}</span></RefLink> },
  ];
  return (
    <div className="prd-grid" ref={watch}>
      <FilterPills fields={FIELDS} value={saved.filters} label="Filters on the list"
        onChange={(filters) => setSaved((s) => ({ ...s, filters }))} />
      <RecordTable<ScheduleRow>
        listName={`${code} privilege list`}
        listTools={false}
        rowKey="id"
        dataSource={rows}
        columns={columns}
        pagination={false}
        sticky
        grid={{
          defs, layout, onLayoutChange: (next) => setSaved((s) => ({ ...s, layout: next })),
          noun: ["document", "documents"], total: schedule.rows.length,
        }}
        rowClassName={(r) => (r.id === selectedId ? "is-current" : "")}
        onRow={(r) => ({
          onClick: () => onSelect(r.id),
          onKeyDown: (ev) => {
            if (ev.target !== ev.currentTarget) return;
            if (ev.key === "Enter" || ev.key === " ") {
              ev.preventDefault();
              onSelect(r.id);
            }
          },
          tabIndex: 0,
          "aria-current": r.id === selectedId ? "true" : undefined,
        })}
        locale={{ emptyText: "No documents are kept back as privileged in this case. Claim privilege on an item in its Review tab to list it here." }}
      />
    </div>
  );
}
