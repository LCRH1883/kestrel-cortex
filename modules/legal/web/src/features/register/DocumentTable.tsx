import { BranchesOutlined, FileTextOutlined, MailOutlined } from "@caseorg/ui/icons";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import type { HTMLAttributes, ReactNode } from "react";
import { documentFilerNames } from "./DocumentFilers";
import { ReplyCell, type ReplyDates } from "./ReplyDate";
import type { RegisterItem } from "./types";
import "./paragraphs/paragraphs.css";

const hasThread = (r: RegisterItem) =>
  r.history.length > 1 || (r.drafts ?? []).length > 0 || (r.version_files ?? []).length > 0;

/** The court documents of the case: those with a date, then those without one. Less-used columns step aside first. */
export function DocumentTable({ code, items, replies, width, selectedId, heading, onRow, thread }: {
  code: string;
  items: RegisterItem[];
  /** The case's reply dates (useReplyDates). */
  replies: ReplyDates;
  /** The width there is for the table; 0 until measured. */
  width: number;
  selectedId: number | null;
  /** A column title with its sort and filter (useListTools). */
  heading: (name: string) => ReactNode;
  onRow: (r: RegisterItem) => HTMLAttributes<HTMLElement>;
  /** What opens under a row: the document's other versions, drafts and files. */
  thread: (r: RegisterItem) => ReactNode;
}) {
  const fits = (least: number) => !width || width >= least;
  const columns: ColumnsType<RegisterItem> = [
    {
      title: heading("Date"), key: "date", width: 134,
      render: (_, r) => (
        <div className="cell2">
          <span className="cell2-plain num">{formatDate(r.meaningful_date, "Undated")}</span>
          {r.meaningful_date && <span className="cell2-sub">{r.date_kind_label}</span>}
        </div>
      ),
    },
    { title: heading("Document"), key: "document", render: (_, r) => <DocumentCell r={r} /> },
    ...(fits(1100) ? [{
      title: heading("Type"), key: "type", width: 170,
      render: (_: unknown, r: RegisterItem) => (
        <div className="cell2" title={`Class ${r.home_class}: ${r.home_class_label}`}>
          <span className="cell2-plain">{r.doc_type.name}</span>
          <span className="cell2-sub">Class {r.home_class}</span>
        </div>
      ),
    }] : []),
    ...(fits(520) ? [{
      title: heading("Filed / sent by"), key: "party", width: 140,
      render: (_: unknown, r: RegisterItem) => documentFilerNames(r).join(", ") || <span className="muted">—</span>,
    }] : []),
    ...(fits(620) ? [{
      title: heading("Reply and answers"), key: "reply", width: 250,
      render: (_: unknown, r: RegisterItem) => <ReplyCell code={code} item={r} replies={replies} />,
    }] : []),
    ...(fits(920) ? [{
      title: heading("Status"), key: "status", width: 110,
      render: (_: unknown, r: RegisterItem) => (
        <span title={r.ended ? `It ${r.ended.text}` : undefined}>{r.ended?.label ?? r.current_version?.status_label ?? "—"}</span>
      ),
    }] : []),
    ...(items.some(hasThread) ? [Table.EXPAND_COLUMN] : []),
  ];
  const table = (rows: RegisterItem[], head: boolean) => (
    <Table<RegisterItem> size="small" pagination={false} rowKey="id" columns={columns} dataSource={rows} tableLayout="fixed"
      showHeader={head} rowClassName={(r) => (r.id === selectedId ? "is-selected" : "")} onRow={onRow}
      expandable={{ columnWidth: 44, expandedRowRender: thread, rowExpandable: hasThread }} />
  );
  const dated = items.filter((r) => r.meaningful_date);
  const undated = items.filter((r) => !r.meaningful_date);
  return (
    <>
      {dated.length > 0 && table(dated, true)}
      {undated.length > 0 && (
        <h2 className="court-list-group">Without a date<span>{undated.length} · the filing or document date is not recorded yet</span></h2>
      )}
      {undated.length > 0 && table(undated, dated.length === 0)}
    </>
  );
}

function DocumentCell({ r }: { r: RegisterItem }) {
  const also = [r.short_name, ...(r.other_names ?? [])].filter(Boolean).join(" · ");
  const label = r.current_version?.evidence?.label;
  const others = r.earlier_version_count;
  return (
    <div className="cell2">
      <span className="cell2-main">{r.display_label}</span>
      {also && <span className="cell2-sub"><span>Also: {also}</span></span>}
      <div className="cell2-sub">
        {r.doc_type.form_number && <span>Form {r.doc_type.form_number}</span>}
        {r.ended && <span className="cell2-warn" title={`It ${r.ended.text}`}>Not in force</span>}
        {others > 0 && (
          <span><BranchesOutlined aria-hidden /> {others} {r.history.some((v) => v.role === "supplement") ? "other" : "earlier"} version{others === 1 ? "" : "s"}</span>
        )}
        {r.served_recipient_count > 0 && <span>Served ({r.served_recipient_count})</span>}
        {r.has_correspondence && <span><MailOutlined aria-hidden /> Correspondence</span>}
        {r.is_paper_only && <span className="cell2-warn"><FileTextOutlined aria-hidden /> Paper only</span>}
        {label && <span className="mono">{label}</span>}
      </div>
    </div>
  );
}
