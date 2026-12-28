import { Table } from "antd";
import type { Key } from "react";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import type { ArchivedRow, PreviewMessage } from "./mailAccountTypes";

/** Messages on the server, to tick before importing. Ones already archived cannot be ticked. */
export function MailMessages({ messages, selectedIds, onSelect }: {
  messages: PreviewMessage[];
  selectedIds: string[];
  onSelect: (ids: string[]) => void;
}) {
  return (
    <Table<PreviewMessage>
      rowKey="remote_id"
      pagination={{ pageSize: 8, hideOnSinglePage: true }}
      dataSource={messages}
      rowSelection={{
        selectedRowKeys: selectedIds,
        onChange: (keys: Key[]) => onSelect(keys.map(String)),
        getCheckboxProps: (record) => ({ disabled: Boolean(record.already_archived) }),
      }}
      columns={[
        {
          title: "Subject",
          dataIndex: "subject",
          render: (v, r) => (
            <span className="mail-line">
              <span>{v || <span className="muted">(no subject)</span>}</span>
              {r.already_archived && <StatusChip tone="neutral">Archived</StatusChip>}
            </span>
          ),
        },
        { title: "From", dataIndex: "sender", ellipsis: true },
        {
          title: "Tags",
          dataIndex: "tags",
          width: 150,
          render: (tags: string[]) =>
            tags?.length ? (
              <span className="mail-tags">
                {tags.map((t) => (
                  <span key={t} className="chip--tag">{t}</span>
                ))}
              </span>
            ) : (
              "—"
            ),
        },
        {
          title: "Sent",
          dataIndex: "sent_at",
          width: 120,
          render: (v: string | null) => formatDate(v, "—"),
        },
        {
          title: "Att.",
          dataIndex: "has_attachments",
          width: 50,
          render: (v: boolean) => (v ? "Yes" : "—"),
        },
        {
          title: "ID",
          dataIndex: "remote_id",
          width: 85,
          ellipsis: true,
          render: (v: string) => <span className="mono">{v}</span>,
        },
      ]}
    />
  );
}

/** What this account already brought in, including mail deleted here since (it is not fetched again). */
export function MailLedger({ rows, folderPath }: { rows: ArchivedRow[]; folderPath: (reference: string) => string }) {
  return (
    <Table
    rowKey="id"
    pagination={{ pageSize: 5, hideOnSinglePage: true }}
    dataSource={rows}
    locale={{ emptyText: "No archived emails recorded for this account yet." }}
    columns={[
      { title: "Folder", dataIndex: "folder", width: 150, ellipsis: true, render: folderPath },
      {
        title: "Evidence / Message-ID",
        render: (_, r) => (
          <span className="mail-ledger">
            {r.evidence_label ? <strong>{r.evidence_label}</strong> : null}{" "}
            <span className="mail-quiet">{r.message_id_header || r.remote_id}</span>
          </span>
        ),
      },
      {
        title: "Status",
        width: 170,
        render: (_, r) =>
          r.still_in_app ? (
            <StatusChip tone="ok">In app</StatusChip>
          ) : (
            <StatusChip tone="neutral" title="It will not be fetched again.">Deleted here</StatusChip>
          ),
      },
      {
        title: "Archived",
        dataIndex: "archived_at",
        width: 180,
        render: (v: string) => <span className="num">{formatDateTime(v)}</span>,
      },
    ]}
  />
  );
}
