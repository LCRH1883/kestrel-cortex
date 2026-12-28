import type { ColumnsType } from "antd/es/table";
import { useMemo } from "react";
import { FilterPills } from "@caseorg/ui/lists/FilterPills";
import { passes, type FilterField, type FilterRow } from "@caseorg/ui/lists/filterRows";
import { normalizeLayout, type GridColumnDef, type GridLayout } from "@caseorg/ui/lists/gridColumns";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useWidth } from "../register/courtList";
import { fitColumns } from "./fitColumns";
import { StatusText } from "./StatusText";
import type { EditionDetail, EntryRow, Preflight } from "./types";
import { entryStatus, type EntryState } from "./words";

const COLUMNS: GridColumnDef[] = [
  { key: "number", title: "Number", defaultWidth: 104, minWidth: 80 },
  { key: "title", title: "Document", defaultWidth: 250, minWidth: 120, required: true },
  // The EV label and an original file show under the title; the columns can be switched on.
  { key: "label", title: "EV label", defaultWidth: 90, minWidth: 70, defaultVisible: false },
  { key: "pages", title: "Pages", defaultWidth: 62, minWidth: 50 },
  { key: "status", title: "Check", defaultWidth: 136, minWidth: 110 },
  { key: "format", title: "Format", defaultWidth: 100, minWidth: 70, defaultVisible: false },
];

const STATE_WORDS: { value: EntryState; label: string }[] = [
  { value: "ready", label: "Ready" },
  { value: "warning", label: "Check by eye" },
  { value: "blocked", label: "Has a problem" },
  { value: "unchecked", label: "Not checked yet" },
  { value: "unavailable", label: "Not available in this case" },
  { value: "produced", label: "Produced" },
];

const FIELDS: FilterField[] = [
  { key: "status", label: "Status", options: STATE_WORDS, ops: ["any", "none"] },
  { key: "format", label: "Format", options: [{ value: "pdf", label: "PDF" }, { value: "native", label: "Original file" }], ops: ["any", "none"] },
];

interface GridState {
  layout: Partial<GridLayout> | null;
  filters: FilterRow[];
}

/** The edition's entries: number, EV label, title, format and status (words and an icon). */
export function EntryGrid({ code, edition, preflight, selectedId, onSelect }: {
  code: string;
  edition: EditionDetail;
  preflight?: Preflight;
  selectedId: number | null;
  onSelect: (id: number) => void;
}) {
  const [saved, setSaved] = useListSetting<GridState>("ProductionEntries", { layout: null, filters: [] });
  const [watch, room] = useWidth();
  const defs = useMemo(() => fitColumns(COLUMNS, room, "title", ["pages"]), [room]);
  const layout = normalizeLayout(defs, saved.layout);
  const statuses = useMemo(
    () => new Map(edition.entries.map((e) => [e.id, entryStatus(e, edition, preflight)])),
    [edition, preflight],
  );
  const rows = edition.entries.filter((e) => passes(
    (field) => field === "status" ? [statuses.get(e.id)?.state ?? ""] : field === "format" ? [e.format] : [],
    saved.filters,
  ));
  const columns: ColumnsType<EntryRow> = [
    {
      key: "number", title: "Number", dataIndex: "production_number",
      render: (n: string | null) => n ? <span className="mono">{n}</span> : <span className="muted">At freeze</span>,
    },
    { key: "label", title: "EV label", dataIndex: "label", render: (l: string) => <RefLink to={evidenceUrl(code, l)}><span className="mono">{l}</span></RefLink> },
    { key: "pages", title: "Pages", dataIndex: "page_count", align: "right", render: (n: number | null) => n ?? <span className="muted">—</span> },
    {
      key: "title", title: "Document", dataIndex: "title",
      render: (t: string, e) => (
        <span className="cell2">
          <span className="cell2-main">{t}</span>
          <span className="cell2-sub">
            <RefLink to={evidenceUrl(code, e.label)}><span className="mono">{e.label}</span></RefLink>
            {e.version > 1 && <span>version {e.version}</span>}
            {e.format !== "pdf" && <span>Original file</span>}
          </span>
        </span>
      ),
    },
    { key: "format", title: "Format", dataIndex: "format_label", render: (_: string, e) => e.format === "pdf" ? "PDF" : "Original file" },
    {
      key: "status", title: "Check",
      render: (_: unknown, e) => {
        const s = statuses.get(e.id)!;
        return <StatusText state={s.state} text={s.text} />;
      },
    },
  ];
  return (
    <div className="prd-grid" ref={watch}>
      <FilterPills fields={FIELDS} value={saved.filters} label="Filters on the documents"
        onChange={(filters) => setSaved((s) => ({ ...s, filters }))} />
      <RecordTable<EntryRow>
        listName={`${code} production entries`}
        listTools={false}
        rowKey="id"
        dataSource={rows}
        columns={columns}
        pagination={false}
        sticky
        grid={{
          defs, layout, onLayoutChange: (next) => setSaved((s) => ({ ...s, layout: next })),
          noun: ["document", "documents"], total: edition.entries.length,
        }}
        rowClassName={(e) => (e.id === selectedId ? "is-current" : "")}
        onRow={(e) => ({
          onClick: () => onSelect(e.id),
          onKeyDown: (ev) => {
            if (ev.target !== ev.currentTarget) return;
            if (ev.key === "Enter" || ev.key === " ") {
              ev.preventDefault();
              onSelect(e.id);
            }
          },
          tabIndex: 0,
          "aria-current": e.id === selectedId ? "true" : undefined,
        })}
        locale={{ emptyText: edition.frozen ? "This edition has no documents." : "No documents yet. Use Add documents to choose evidence for this production." }}
      />
    </div>
  );
}
