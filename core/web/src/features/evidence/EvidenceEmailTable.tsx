import { PaperClipOutlined, StarOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceEmailUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { previewWarning, selectionKey, sender, sentDay, sentText, subject, type EvidenceEmail } from "./evidenceEmail";
import { FlagBadges } from "./FlagBadges";

/** Email evidence as a table: From, Subject, Files, Label, Sent. In a narrow list the sender moves under the subject. */
export function EvidenceEmailTable({ code, rows, current, threads, loading, empty, checked, pinned, all, onCheck, onOpen,
  heading, rating, menuFor, children }: {
  code: string;
  rows: EvidenceEmail[];
  current?: EvidenceEmail;
  /** Emails of one conversation stand together, with its size on the first. */
  threads: boolean;
  loading: boolean;
  empty: ReactNode;
  checked: string[];
  /** The open email, shown although it does not match: it cannot be ticked. */
  pinned?: string;
  /** Every email that matches, for "Select all". */
  all: EvidenceEmail[];
  onCheck: (keys: string[]) => void;
  onOpen: (row: EvidenceEmail, replace?: boolean) => void;
  heading: (key: string) => ReactNode;
  rating: (label: string) => string | undefined;
  menuFor: (row: EvidenceEmail) => ContextMenuItem[];
  children?: ReactNode;
}) {
  const box = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(1000);
  const rowMenu = useContextMenuAt();
  const watch = useCallback((element: HTMLDivElement | null) => {
    box.current = element;
    if (!element) return;
    const resize = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    resize.observe(element);
    return () => resize.disconnect();
  }, []);
  useEffect(() => {
    if (current) box.current?.querySelector(`[data-row-key="${CSS.escape(current.label)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current?.label, rows]); // eslint-disable-line react-hooks/exhaustive-deps

  function move(event: KeyboardEvent) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    if ((event.target as HTMLElement).closest("input, textarea, .ant-select")) return;
    event.preventDefault();
    const at = rows.findIndex((r) => r.label === current?.label);
    const next = rows[at + (event.key === "ArrowDown" ? 1 : -1)];
    if (next) onOpen(next, true);
  }

  const narrow = width < 640;
  const files = (row: EvidenceEmail) => !!row.attachment_count && <span className="ev-mail-files num">
    <PaperClipOutlined aria-label="Attachments" /> {row.attachment_count}</span>;
  const notes = (row: EvidenceEmail, index: number) => {
    const list = [
      narrow && <span key="from" className="ev-mail-from">{sender(row)}</span>,
      threads && row.thread_count > 1 && rows[index - 1]?.thread_id !== row.thread_id &&
        <span key="thread">{row.thread_count} messages in thread</span>,
      rating(row.label) && <span key="rating"><StarOutlined /> {rating(row.label)}</span>,
      previewWarning(row.parse_status) && <span key="preview" className="ev-mail-warn"><WarningOutlined />{" "}
        {row.parse_status === "partial" ? "Partial preview" : "Preview unavailable"}</span>,
      !!row.flags.length && <FlagBadges key="flags" flags={row.flags} />,
      narrow && !!row.attachment_count && <span key="files">{files(row)}</span>,
    ].filter(Boolean);
    return !!list.length && <div className="ev-mail-notes">{list}</div>;
  };
  const columns: ColumnsType<EvidenceEmail> = [
    ...(narrow ? [] : [{
      key: "from", title: heading("From"), width: width < 860 ? 150 : 200,
      render: (_: unknown, row: EvidenceEmail) => <span className="cell-ellipsis ev-mail-from" title={sender(row)}>{sender(row)}</span>,
    }]),
    { key: "subject", title: heading("Subject"), render: (_, row, index) => (
      <div className={threads && rows[index - 1]?.thread_id === row.thread_id ? "ev-mail-reply" : undefined}>
        <span className="cell-ellipsis ev-mail-subject" title={subject(row)}>{subject(row)}</span>
        {notes(row, index)}
      </div>
    ) },
    ...(narrow ? [] : [{ key: "files", title: <span title="Attachments">Files</span>, width: 62,
      render: (_: unknown, row: EvidenceEmail) => files(row) }]),
    { key: "label", title: "Label", width: 88,
      render: (_, row) => <RefLink className="id" to={evidenceEmailUrl(code, row.label)}>{row.label}</RefLink> },
    { key: "sent", title: <span title="On the sender's own clock">{heading("Sent")}</span>, width: 112,
      render: (_, row) => <time className="num" title={sentText(row)}>{sentDay(row)}</time> },
  ];
  return (
    <div ref={watch} id="email-list" className="dense-table ev-table ev-mail-table" tabIndex={0} role="region"
      aria-label="Evidence emails. Use the up and down arrow keys to move between emails." onKeyDown={move}>
      <Table<EvidenceEmail> rowKey="label" size="small" tableLayout="fixed" sticky pagination={false} loading={loading}
        dataSource={rows} columns={columns} locale={{ emptyText: loading ? null : empty }}
        rowClassName={(row) => (row.label === current?.label ? "is-selected" : "")}
        rowSelection={{
          columnWidth: 44,
          selectedRowKeys: rows.filter((r) => checked.includes(selectionKey(r))).map((r) => r.label),
          onSelect: (row, on) => onCheck(on ? [...checked, selectionKey(row)] : checked.filter((k) => k !== selectionKey(row))),
          onSelectAll: (on) => onCheck(on ? all.map(selectionKey) : []),
          getTitleCheckboxProps: () => ({ "aria-label": "Select all matching emails", disabled: loading || !all.length }),
          getCheckboxProps: (row) => ({ "aria-label": `Select ${row.label}`, disabled: loading || row.label === pinned }),
        }}
        onRow={(row) => ({ ...rowMenu.bind(() => menuFor(row)), onClick: () => onOpen(row), "aria-selected": row.label === current?.label })} />
      {children}
      {rowMenu.menu}
    </div>
  );
}
