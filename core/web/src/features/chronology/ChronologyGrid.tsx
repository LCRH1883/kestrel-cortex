import { SortAscendingOutlined, SortDescendingOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Select, Space } from "antd";
import type { ColumnsType } from "antd/es/table";
import { createContext, useContext, useId, useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type ReactNode } from "react";
import { RecordTable } from "@caseorg/ui/lists/RecordTable";
import type { GridLayout } from "@caseorg/ui/lists/gridColumns";
import { gridApi, type BulkStep } from "./gridApi";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, readerUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { arrange } from "@caseorg/ui/lists/gridColumns";
import { dateText, monthGroups } from "./eventDates";
import { COLUMNS, type GridSort } from "./gridModel";
import { disputedText, sourceWhere, type ChronEvent, type PartyChoice } from "./types";

type EditKey = "event" | "date" | "issues" | "people" | "tags";
const QUALIFIERS = [
  { value: "on", label: "On" },
  { value: "about", label: "About" },
  { value: "before", label: "Before" },
  { value: "after", label: "After" },
  { value: "none", label: "No date" },
];

/** Status as a mark and a word, never colour alone. */
function EventStatus({ e }: { e: ChronEvent }) {
  if (e.disputed) {
    return <StatusChip tone="warn" title={disputedText(e)}>Disputed</StatusChip>;
  }
  if (e.account_count === 0) return <StatusChip>No account yet</StatusChip>;
  if (e.account_count === 1) return <StatusChip>One account</StatusChip>;
  // Dates that can both be right, such as "March 2024" and "12 March 2024", are not the same as dates that agree.
  if (e.accounts.some((a) => a.date_mark && a.date_mark.mark !== "same_date")) return <StatusChip>{e.account_count} accounts</StatusChip>;
  return <StatusChip tone="ok">Accounts agree</StatusChip>;
}

/** A month's heading, drawn as a table row between the events. */
interface MonthRow {
  id: number;
  month: { title: string; count: number; gap?: string };
}
const isMonth = (row: ChronEvent | MonthRow): row is MonthRow => "month" in row;

/** Double-click or Enter edits in place; Escape cancels. The focused event cell also opens the event on the right. */
/** One grid cell. The grid has a single Tab stop (the grid sets each cell's tabIndex): arrow keys move between cells. */
function Cell({ label, edit, onEdit, onFocus, children, col }: {
  label: string; edit?: ReactNode; onEdit?: () => void; onFocus?: () => void; children: ReactNode; col: string;
}) {
  const help = useContext(GridHelp);
  if (edit) return <div className="chr-cell-edit">{edit}</div>;
  return (
    <div className="chr-cell" role={onEdit ? "button" : "group"} data-col={col} aria-describedby={help}
      aria-label={onEdit ? `${label}. Press Enter to edit.` : label}
      onFocus={onFocus}
      onDoubleClick={onEdit}
      onKeyDown={(e) => {
        if (e.key === "Enter" && onEdit && e.target === e.currentTarget) {
          e.preventDefault();
          e.stopPropagation();
          onEdit();
        }
      }}>
      {children}
    </div>
  );
}

/** The id of the grid's keyboard help, read out after each cell. */
const GridHelp = createContext<string | undefined>(undefined);

function SetEditor({ value, options, mode = "multiple", label, onSave, onCancel }: {
  value: string[]; options: { value: string; label: string }[]; mode?: "multiple" | "tags"; label: string;
  onSave: (next: string[]) => void; onCancel: () => void;
}) {
  const [next, setNext] = useState(value);
  return (
    <Space.Compact block>
      <Select autoFocus defaultOpen mode={mode} aria-label={label} value={next} onChange={setNext} style={{ minWidth: 160, flex: 1 }}
        optionFilterProp="label" options={options}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }} />
      <Button size="small" type="primary" onClick={() => onSave(next)}>Save</Button>
      <Button size="small" onClick={onCancel} aria-label="Cancel editing">×</Button>
    </Space.Compact>
  );
}

function DateEditor({ event, onSave, onCancel }: {
  event: ChronEvent; onSave: (body: Record<string, unknown>) => void; onCancel: () => void;
}) {
  const [qualifier, setQualifier] = useState(event.dated ? event.date_qualifier ?? "on" : "none");
  const [day, setDay] = useState(event.precision === "day" ? event.date_start ?? "" : "");
  const coarse = event.dated && (event.precision !== "day" || !!event.date_end);
  const save = () => onSave(qualifier === "none"
    ? { precision: "unknown", date_start: null, date_end: null }
    : { precision: "day", date_start: day, date_end: null, date_qualifier: qualifier });
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onCancel(); }
    if (e.key === "Enter") { e.preventDefault(); save(); }
  };
  return (
    <div className="chr-date-edit" onKeyDown={keys}>
      <Space.Compact block>
        <Select aria-label="Date is" value={qualifier} onChange={setQualifier} options={QUALIFIERS} style={{ width: 96 }} autoFocus />
        {qualifier !== "none" && (
          <Input type="date" aria-label="Day" value={day} onChange={(e) => setDay(e.target.value)} style={{ width: 150 }} />
        )}
      </Space.Compact>
      {coarse && <div className="note">Month, year and range dates are edited in the panel on the right.</div>}
      <Space size={4} style={{ marginTop: 4 }}>
        <Button size="small" type="primary" disabled={qualifier !== "none" && !day} onClick={save}>Save</Button>
        <Button size="small" onClick={onCancel}>Cancel</Button>
      </Space>
    </div>
  );
}

export function ChronologyGrid({ code, rows, total, layout, onResize, sort, onSort, selectedId, onSelect,
  ticked, onTick, claims, people, tags, rowProps, grip }: {
  code: string;
  rows: ChronEvent[];
  total: number;
  layout: GridLayout;
  /** A column was dragged to a new width. */
  onResize: (column: string, width: number) => void;
  sort: GridSort;
  onSort: (sort: GridSort) => void;
  selectedId?: number;
  /** ``reveal`` false when keyboard focus moved onto the event (select it, but leave the panels as they are). */
  onSelect: (id: number, reveal?: boolean) => void;
  ticked: number[];
  onTick: (ids: number[]) => void;
  claims: { value: string; label: string }[];
  people: PartyChoice[];
  tags: string[];
  rowProps?: (e: ChronEvent) => Record<string, unknown>;
  /** The drag grip of a row, while the grid is in the person's own order. */
  grip?: (id: number) => ReactNode;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [editing, setEditing] = useState<{ id: number; col: EditKey } | null>(null);
  const [text, setText] = useState("");
  const done = () => { setEditing(null); void qc.invalidateQueries({ queryKey: ["chronology", code] }); };
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) => gridApi.patch(code, id, body),
    onSuccess: done,
    onError: (e: Error) => message.error(e.message),
  });
  const steps = useMutation({
    mutationFn: async (list: BulkStep[]) => { for (const s of list) await gridApi.bulk(code, s); },
    onSuccess: done,
    onError: (e: Error) => message.error(e.message),
  });

  function saveSet(e: ChronEvent, col: "issues" | "people" | "tags", before: string[], after: string[]) {
    const added = after.filter((v) => !before.includes(v));
    const removed = before.filter((v) => !after.includes(v));
    const step = (op: "add" | "remove", v: string): BulkStep => col === "issues"
      ? { op: `${op}_issue`, ids: [e.id], issue: v }
      : col === "tags" ? { op: `${op}_tag`, ids: [e.id], tag: v }
        : { op: `${op}_person`, ids: [e.id], person: Number(v) };
    const list = [...added.map((v) => step("add", v)), ...removed.map((v) => step("remove", v))];
    if (list.length) steps.mutate(list);
    else setEditing(null);
  }
  const isEditing = (e: ChronEvent, col: EditKey) => editing?.id === e.id && editing.col === col;
  const start = (e: ChronEvent, col: EditKey) => () => {
    if (e.archived) return;
    if (col === "event") setText(e.description);
    setEditing({ id: e.id, col });
  };
  const sortTitle = (title: string, asc: GridSort, desc: GridSort) => {
    const on = sort === asc || sort === desc;
    return (
      <button type="button" className="chr-sort" aria-label={`Sort by ${title}`}
        onClick={() => onSort(sort === asc ? desc : asc)}>
        {title} {on && (sort === desc ? <SortDescendingOutlined aria-label="newest or last first" /> : <SortAscendingOutlined aria-label="oldest or first first" />)}
      </button>
    );
  };
  const everyoneIn = (e: ChronEvent) => [...new Map(e.roles.map((r) => [r.party.id, r])).values()];
  const personIds = (e: ChronEvent) => [...new Set(e.roles.map((r) => String(r.party.id)))];

  const columns: ColumnsType<ChronEvent> = [
    {
      key: "date", title: sortTitle("Date", "date", "-date"),
      render: (_, e) => (
        <Cell col="date" label={`Date ${dateText(e.date_label)}`} onEdit={e.archived ? undefined : start(e, "date")}
          edit={isEditing(e, "date") && <DateEditor event={e} onCancel={() => setEditing(null)}
            onSave={(body) => patch.mutate({ id: e.id, body })} />}>
          <span className="chr-g-date">{dateText(e.date_label)}</span>
          {e.date_text && <span className="chr-g-sub">“{e.date_text}”</span>}
        </Cell>
      ),
    },
    {
      key: "event", title: sortTitle("Event", "event", "event"),
      render: (_, e) => (
        <Cell col="event" label={`Event ${e.description}`} onFocus={() => onSelect(e.id, false)}
          onEdit={e.archived ? undefined : start(e, "event")}
          edit={isEditing(e, "event") && (
            <Input.TextArea autoFocus autoSize aria-label="Event wording" value={text} maxLength={5000}
              onChange={(ev) => setText(ev.target.value)}
              onBlur={() => (text.trim() && text !== e.description ? patch.mutate({ id: e.id, body: { description: text } }) : setEditing(null))}
              onKeyDown={(ev) => {
                if (ev.key === "Escape") { ev.stopPropagation(); setEditing(null); }
                if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); (ev.target as HTMLTextAreaElement).blur(); }
              }} />
          )}>
          <span className="chr-g-event">{e.description}</span>
          {e.archived && (
            <span className="chr-g-sub">
              Archived{e.merged_into ? ` · merged into event ${e.merged_into}` : ""}
            </span>
          )}
        </Cell>
      ),
    },
    {
      key: "people", title: "People",
      render: (_, e) => (
        <Cell col="people" label={`People: ${e.roles.map((r) => r.party.name).join(", ") || "none"}`}
          onEdit={e.archived ? undefined : start(e, "people")}
          edit={isEditing(e, "people") && <SetEditor label="People in the event" value={personIds(e)}
            options={people.map((p) => ({ value: String(p.id), label: p.name }))}
            onCancel={() => setEditing(null)} onSave={(next) => saveSet(e, "people", personIds(e), next)} />}>
          {everyoneIn(e).length === 0 && <span className="muted">—</span>}
          {everyoneIn(e).slice(0, 1).map((r) => (
            <span key={r.party.id} className="chip chip--person chr-g-chip" title={`${r.party.name} · ${r.role_label}`}>{r.party.name}</span>
          ))}
          {everyoneIn(e).length > 1 && (
            <span className="chr-g-sub" title={everyoneIn(e).slice(1).map((r) => r.party.name).join(", ")}>
              and {everyoneIn(e).length - 1} more
            </span>
          )}
        </Cell>
      ),
    },
    {
      key: "issues", title: "Issues",
      render: (_, e) => {
        const mine = e.claims.filter((c) => c.case === code);
        return (
          <Cell col="issues" label={`Issues: ${mine.map((c) => c.claim).join(", ") || "none"}`}
            onEdit={e.archived ? undefined : start(e, "issues")}
            edit={isEditing(e, "issues") && <SetEditor label="Issues" value={mine.map((c) => c.claim)} options={claims}
              onCancel={() => setEditing(null)} onSave={(next) => saveSet(e, "issues", mine.map((c) => c.claim), next)} />}>
            {mine.map((c, i) => <span key={c.claim}>{i > 0 && ", "}
              <RefLink className="id" to={claimUrl(code, c.claim)} title={c.title}>{c.claim}</RefLink></span>)}
          </Cell>
        );
      },
    },
    {
      key: "sources", title: "Sources",
      render: (_, e) => {
        const cited = e.accounts.filter((a) => a.source);
        const first = cited[0];
        const src = first?.source;
        return (
          <Cell col="sources" label={src ? `Source ${src.label} ${sourceWhere(src)}` : "No source"}>
            {!src ? <span className="muted">—</span> : (
              <span className="chr-g-cite"><RefLink className="id" to={readerUrl(first.visible_in.includes(code) ? code : first.visible_in[0] ?? code,
                src.label, src.version, src.page_start ?? 1, { anchor: src.anchor_id })}>{src.label}</RefLink>{" "}
                <span className="muted">{sourceWhere(src).replace("PDF ", "")}</span></span>
            )}
            {cited.length > 1 && <span className="chr-g-sub">and {cited.length - 1} more</span>}
          </Cell>
        );
      },
    },
    { key: "status", title: "Status", render: (_, e) => <Cell col="status" label="Status"><EventStatus e={e} /></Cell> },
    {
      key: "tags", title: "Tags",
      render: (_, e) => (
        <Cell col="tags" label={`Tags: ${(e.tags ?? []).join(", ") || "none"}`} onEdit={e.archived ? undefined : start(e, "tags")}
          edit={isEditing(e, "tags") && <SetEditor label="Tags" mode="tags" value={e.tags ?? []}
            options={tags.map((t) => ({ value: t, label: t }))}
            onCancel={() => setEditing(null)} onSave={(next) => saveSet(e, "tags", e.tags ?? [], next)} />}>
          {(e.tags ?? []).map((t) => <span key={t} className="chip chip--tag chr-g-chip">{t}</span>)}
        </Cell>
      ),
    },
    { key: "kind", title: "Kind", render: (_, e) => <Cell col="kind" label="Kind">{e.kind_label}</Cell> },
    { key: "notes", title: "Notes", render: (_, e) => <Cell col="notes" label="Notes"><span className="chr-g-notes">{e.notes}</span></Cell> },
    {
      key: "added", title: sortTitle("Added", "added", "-added"),
      render: (_, e) => <Cell col="added" label="Added">{e.created_at ? formatDate(e.created_at) : ""}</Cell>,
    },
  ];

  // In date order the months stand as headings between the events. A heading spans the row and takes no focus.
  const drawn: (ChronEvent | MonthRow)[] = sort === "date" || sort === "-date"
    ? monthGroups(rows).flatMap((g, i) => [{ id: -(i + 1), month: { title: g.title, count: g.rows.length, gap: g.gap } }, ...g.rows])
    : rows;
  const shown = arrange(COLUMNS, layout).map((c) => c.key);
  const spanned = columns.map((col) => ({
    ...col,
    onCell: (row: ChronEvent) => (isMonth(row) ? { colSpan: 0 } : {}),
    render: (value: unknown, row: ChronEvent, index: number) => (isMonth(row) ? null : col.render?.(value, row, index) as ReactNode),
  }));

  // One Tab stop for the whole grid (the last cell used), so Tab goes on to the bulk bar; arrow keys move between
  // cells, Home and End to the ends of a row, Space ticks the row. Row checkboxes stay clickable but leave Tab order.
  const root = useRef<HTMLDivElement>(null);
  const active = useRef<string | null>(null);
  const helpId = useId();
  const keyOf = (cell: HTMLElement) => `${cell.closest("tr")?.getAttribute("data-row-key")}:${cell.dataset.col}`;
  const cellsOf = (scope: ParentNode, selector = "") =>
    Array.from(scope.querySelectorAll<HTMLElement>(`.chr-cell[data-col]${selector}`));
  function rove() {
    const el = root.current;
    if (!el) return;
    const cells = cellsOf(el.querySelector("tbody") ?? el);
    const current = cells.find((c) => keyOf(c) === active.current) ?? cells.find((c) => c.dataset.col === "event") ?? cells[0];
    for (const c of cells) c.tabIndex = c === current ? 0 : -1;
    el.querySelectorAll<HTMLInputElement>("tbody .ant-table-selection-column input").forEach((i) => { i.tabIndex = -1; });
    el.querySelectorAll<HTMLElement>("tbody a").forEach((a) => { a.tabIndex = -1; });
  }
  useLayoutEffect(rove);
  function onFocusIn(ev: FocusEvent<HTMLDivElement>) {
    const cell = (ev.target as HTMLElement).closest<HTMLElement>(".chr-cell[data-col]");
    if (!cell || keyOf(cell) === active.current) return;
    active.current = keyOf(cell);
    rove();
  }
  function onKeys(ev: KeyboardEvent<HTMLDivElement>) {
    if (editing) return;
    const cell = ev.target as HTMLElement;
    if (!cell.matches(".chr-cell[data-col]")) return;
    const inRow = cellsOf(cell.closest("tr") ?? cell);
    const inCol = cellsOf(ev.currentTarget, `[data-col="${cell.dataset.col}"]`);
    const go: Record<string, HTMLElement | undefined> = {
      ArrowDown: inCol[inCol.indexOf(cell) + 1],
      ArrowUp: inCol[inCol.indexOf(cell) - 1],
      ArrowRight: inRow[inRow.indexOf(cell) + 1],
      ArrowLeft: inRow[inRow.indexOf(cell) - 1],
      Home: inRow[0],
      End: inRow[inRow.length - 1],
    };
    if (ev.key in go) {
      ev.preventDefault();
      go[ev.key]?.focus();
      return;
    }
    // Enter on a cell that is not edited here follows its reference (the source page).
    if (ev.key === "Enter" && cell.querySelector("a")) {
      ev.preventDefault();
      cell.querySelector<HTMLElement>("a")?.click();
      return;
    }
    if (ev.key === " ") {
      ev.preventDefault();
      const id = Number(cell.closest("tr")?.getAttribute("data-row-key"));
      if (!rows.some((e) => e.id === id)) return;
      onTick(ticked.includes(id) ? ticked.filter((t) => t !== id) : [...ticked, id]);
    }
  }

  return (
    <GridHelp.Provider value={helpId}>
      <div className="chr-grid" ref={root} onKeyDown={onKeys} onFocus={onFocusIn}>
        <p id={helpId} className="sr-only">Arrow keys move between cells. Enter edits a cell or opens its source, Space ticks its row.</p>
        <RecordTable<ChronEvent>
          listName={`${code} chronology`}
          listTools={false}
          rowKey="id"
          dataSource={drawn as ChronEvent[]}
          columns={spanned}
          tableLayout="fixed"
          pagination={false}
          sticky
          grid={{ defs: COLUMNS, layout, noun: ["event", "events"], total,
            onLayoutChange: (next) => {
              const moved = COLUMNS.find((c) => next.widths[c.key] !== layout.widths[c.key]);
              if (moved) onResize(moved.key, next.widths[moved.key] ?? moved.defaultWidth);
            } }}
          scroll={{ x: undefined }}
          rowClassName={(e) => isMonth(e) ? "chr-month" : [e.id === selectedId ? "is-current" : "", e.archived ? "is-archived" : ""].join(" ")}
          onRow={(e) => isMonth(e) ? {} : ({ onClick: () => onSelect(e.id), "aria-current": e.id === selectedId ? "true" : undefined, id: `event-${e.id}`, ...rowProps?.(e) })}
          rowSelection={{
            selectedRowKeys: ticked,
            columnWidth: grip ? 60 : 44,
            onCell: (e) => (isMonth(e) ? { colSpan: shown.length + 1 } : {}),
            renderCell: (_on, e, _i, box) => isMonth(e) ? (
              <div className="chr-month-line">
                <b>{e.month.title}</b> <span>{e.month.count} {e.month.count === 1 ? "event" : "events"}</span>
                {e.month.gap && <span className="chr-month-gap">{e.month.gap}</span>}
              </div>
            ) : <>{grip?.(e.id)}{box}</>,
            fixed: true,
            getCheckboxProps: (e) => isMonth(e) ? { disabled: true } : ({ "aria-label": `Tick ${dateText(e.date_label)}: ${e.description}` }),
            onSelect: (e, on) => onTick(on ? [...ticked.filter((id) => id !== e.id), e.id] : ticked.filter((id) => id !== e.id)),
            onSelectAll: (on, _selected, changed) => {
              const ids = changed.map((r) => r.id);
              onTick(on ? [...ticked, ...ids.filter((id) => !ticked.includes(id))] : ticked.filter((id) => !ids.includes(id)));
            },
          }}
        />
      </div>
    </GridHelp.Provider>
  );
}
