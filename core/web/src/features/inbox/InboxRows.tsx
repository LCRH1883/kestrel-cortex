import { Table, type TableColumnType, type TableProps } from "antd";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import "../evidence/dense.css";
import { InboxColumnHeader, useInboxColumns } from "./InboxColumnLayout";
import { compactUnder, INBOX_SELECTION_WIDTH, type DataColumn } from "./inboxColumnWidths";
import type { useInboxRowMenu } from "./inboxMenus";
import { INBOX_PAGE_SIZE, inboxPage } from "./inboxQueues";
import type { InboxRow } from "./types";
import "./inboxRows.css";

/**
 * The rows of Inbox › Files and Inbox › Mail: always as wide as its place (less-used columns step aside), columns that
 * resize, arrow keys that open the next row, tick boxes and the row menu.
 */
export function InboxTable({ correspondence = false, rows, open, selectedId, resetPage, onOpen, checked, setChecked, rowMenu, columns, compact,
  loading, empty, label, onChange, onPage }: {
  correspondence?: boolean;
  rows: InboxRow[];
  open?: InboxRow;
  selectedId: number | null;
  /** The list starts at the open row's page again when this changes. */
  resetPage: string;
  onOpen: (id: number, replace?: boolean) => void;
  checked: number[];
  setChecked: (ids: number[]) => void;
  rowMenu: ReturnType<typeof useInboxRowMenu>;
  /** Every column, given the ones that fit; `title` is plain text. */
  columns: (shown: DataColumn[]) => (TableColumnType<InboxRow> & { key: DataColumn; title: string })[];
  /** One column that holds the whole row where there is no room for more. */
  compact?: TableColumnType<InboxRow>;
  loading: boolean;
  empty: ReactNode;
  label: string;
  onChange?: TableProps<InboxRow>["onChange"];
  /** Told which rows the visible page holds. */
  onPage?: (ids: number[]) => void;
}) {
  const layout = useInboxColumns(correspondence);
  const table = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  const watch = useCallback((element: HTMLDivElement | null) => {
    table.current = element;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  const all = columns([]).map((c) => c.key);
  const { shown, subject } = layout.fit(all, width);
  const small = !!compact && width > 0 && width < compactUnder(all);
  const wide = columns(shown).filter((c) => shown.includes(c.key))
    .map((c) => ({ ...c, ...layout.column(c.key, c.title, subject) }));
  const total = INBOX_SELECTION_WIDTH + wide.reduce((sum, c) => sum + (typeof c.width === "number" ? c.width : 0), 0);

  const openIndex = rows.findIndex((r) => r.id === selectedId);
  const [page, setPage] = useState(1);
  const selectedPage = inboxPage(openIndex);
  useEffect(() => setPage(selectedPage), [selectedId, selectedPage, resetPage]);
  useEffect(() => {
    if (open) table.current?.querySelector(`[data-row-key="${open.id}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open?.id, openIndex, page]); // eslint-disable-line react-hooks/exhaustive-deps

  const visible = rows.slice((page - 1) * INBOX_PAGE_SIZE, page * INBOX_PAGE_SIZE).map((r) => r.id).join(",");
  useEffect(() => onPage?.(visible ? visible.split(",").map(Number) : []), [visible, onPage]);

  function onKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if ((e.target as HTMLElement).closest("input, textarea, .ant-select, .ant-pagination")) return;
    e.preventDefault();
    if (!rows.length) return;
    const i = rows.findIndex((r) => r.id === open?.id);
    const next = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1);
    onOpen(rows[next].id, true);
    if ((e.target as HTMLElement).closest(".inbox-mail-row")) {
      table.current?.querySelector<HTMLButtonElement>(`[data-row-key="${rows[next].id}"] .inbox-mail-row`)?.focus();
    }
  }

  return (
    <div ref={watch} className={`dense-table inbox-table${small ? " inbox-mail-compact" : ""}`} tabIndex={0} role="region"
      aria-label={label} onKeyDown={onKey}>
      <Table<InboxRow>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={rows}
        pagination={{ current: page, onChange: setPage, pageSize: INBOX_PAGE_SIZE, showSizeChanger: false, hideOnSinglePage: true, size: "small" }}
        tableLayout="fixed"
        sticky
        scroll={small ? undefined : { x: total }}
        components={small ? undefined : { header: { cell: InboxColumnHeader } }}
        onChange={onChange}
        rowClassName={(r) => (r.id === open?.id ? "is-selected" : "")}
        rowSelection={{
          columnWidth: INBOX_SELECTION_WIDTH,
          selectedRowKeys: checked,
          onChange: (keys) => setChecked(keys as number[]),
          getTitleCheckboxProps: () => ({ "aria-label": "Select all shown" }),
          getCheckboxProps: (r) => ({ "aria-label": `Select ${r.label}` }),
        }}
        onRow={(r) => ({ ...rowMenu.rowProps(r), onClick: () => onOpen(r.id), "aria-selected": r.id === open?.id })}
        locale={{ emptyText: loading ? null : empty }}
        columns={small ? [compact] : [...wide, {
          key: "spacer",
          onHeaderCell: () => ({ className: "inbox-column-spacer", "aria-hidden": true }),
          onCell: () => ({ className: "inbox-column-spacer", "aria-hidden": true }),
        }]}
      />
      {rowMenu.nodes}
    </div>
  );
}
