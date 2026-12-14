import { WarningOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Table } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import {
  sourceTarget,
  sourceWords,
  type ExhibitRecord,
} from "@caseorg/core-web/features/chats/exhibits/exhibit";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import {
  COPIES_PAGE_SIZE,
  changedWords,
  copiesPath,
  printedWords,
  warningWords,
  type CopyPage,
  type CopyPrinted,
} from "./copies";

export type CopyRow = ExhibitRecord & CopyPrinted;

/** Page 1 is shared with the left panel's count, so opening the list asks nothing twice. */
export function useChatExhibitCopies(code: string, page = 1) {
  return useQuery({
    queryKey: ["evidence", code, "chat-exhibit-copies", page],
    queryFn: () => api<CopyPage<CopyRow>>(copiesPath(code, page)),
    placeholderData: keepPreviousData,
  });
}

/**
 * Every exhibit copy of chat messages made in this case, newest first: its evidence label, when and by whom it was
 * made, the chats it was made from (links that open the chat at the messages printed), what it printed, and what
 * changed in its sources since. A changed source is a warning mark with words, never colour alone.
 */
export function ChatExhibitCopies({ code }: { code: string }) {
  const [page, setPage] = useState(1);
  const copies = useChatExhibitCopies(code, page);
  const rows = copies.data?.exhibits ?? [];
  const changed = rows.filter((r) => r.warnings.length > 0).length;
  return (
    <>
      <Toolbar>
        <strong>Exhibit copies of chats</strong>
        <span className="muted num">{copies.data ? `${copies.data.count} made in ${code}` : ""}</span>
        {changed > 0 && (
          <span className="u4-copy-changed">
            <WarningOutlined aria-hidden /> {changedWords(changed, rows.length)}
          </span>
        )}
      </Toolbar>
      <div className="u4-scroll">
        {copies.isError && (
          <Alert type="error" banner title="Could not load the exhibit copies" description={String(copies.error)} />
        )}
        <Table<CopyRow>
          className="u4-table u4-copies"
          size="small"
          rowKey="id"
          loading={copies.isPending}
          dataSource={rows}
          aria-label={`Exhibit copies of chat messages made in ${code}`}
          locale={{
            emptyText:
              "No exhibit copies yet. Make one from a chat or a kept excerpt in Chats (Make exhibit PDF…); " +
              "it is saved as its own evidence item.",
          }}
          pagination={
            (copies.data?.count ?? 0) > COPIES_PAGE_SIZE
              ? {
                  current: page,
                  pageSize: COPIES_PAGE_SIZE,
                  total: copies.data?.count,
                  size: "small",
                  showSizeChanger: false,
                  onChange: setPage,
                }
              : false
          }
          columns={[
            {
              title: "Label",
              width: 96,
              render: (_, r) =>
                r.label ? (
                  <RefLink to={evidenceUrl(code, r.label)} title={`Open ${r.label} in Evidence`}>
                    <span className="mono">{r.label}</span>
                  </RefLink>
                ) : (
                  <span className="muted" title="This copy is no longer an evidence item of this case">
                    not in this case
                  </span>
                ),
            },
            {
              title: "Title and sources",
              render: (_, r) => (
                <>
                  <div className="u4-ell" title={r.title}>
                    {r.title}
                  </div>
                  <ul className="u4-copy-sources">
                    {r.made_from.map((s, i) => {
                      const at = sourceTarget(s);
                      return (
                        <li key={i}>
                          {at && (
                            <RefLink to={chatUrl(code, at.label, at)} title={`Open ${at.label} at ${s.span}`}>
                              <span className="mono">{at.label}</span>
                            </RefLink>
                          )}{" "}
                          <span className="muted">{sourceWords(s)}</span>
                        </li>
                      );
                    })}
                  </ul>
                  {r.warnings.length > 0 && (
                    <ul className="u4-copy-warnings" aria-label={`Changes since ${r.label ?? "this copy"} was made`}>
                      {r.warnings.map((w, i) => (
                        <li key={i}>
                          <WarningOutlined aria-hidden /> {w.detail}
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              ),
            },
            {
              title: "Made",
              width: 148,
              render: (_, r) => (
                <>
                  <div className="num">{formatDateTime(r.created_at)}</div>
                  <div className="muted u4-ell">{r.created_by ? `by ${r.created_by}` : ""}</div>
                </>
              ),
            },
            { title: "Pages", dataIndex: "pages", width: 60, align: "right", className: "num" },
            { title: "Printed with", width: 190, render: (_, r) => printedWords(r) },
            {
              title: "Sources",
              width: 150,
              render: (_, r) =>
                r.warnings.length > 0 ? (
                  <span className="u4-copy-changed">
                    <WarningOutlined aria-hidden /> {warningWords(r.warnings.length)}
                  </span>
                ) : (
                  <span className="muted">As when made</span>
                ),
            },
          ]}
        />
      </div>
    </>
  );
}
