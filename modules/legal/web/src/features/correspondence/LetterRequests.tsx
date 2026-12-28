import { CheckOutlined, CloseOutlined, EditOutlined, HistoryOutlined, LinkOutlined, PlusOutlined, RollbackOutlined } from "@caseorg/ui/icons";
import { Alert, Button } from "antd";
import { useState } from "react";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { ActivitySource } from "./ActivityLine";
import type { RecordKind } from "./LinkRecordModal";
import { today, type LetterRequestsData } from "./requestsApi";
import { RequestForm } from "./RequestForm";
import { askedLine, requestState, type RequestRow } from "./requestWords";

/** What this letter asks for, one row each: from whom, by when, whether it was answered, and the reply. */
export function LetterRequests({ code, data, sent, onLink }: {
  code: string;
  /** You sent this letter: what it asks for is what you ask. */
  sent: boolean;
  data: LetterRequestsData;
  onLink: (kind: RecordKind, request?: number) => void;
}) {
  const [editing, setEditing] = useState<"new" | RequestRow>();
  const { query, record, requests, activity, create, change } = data;
  const open = editing && editing !== "new" ? editing : undefined;
  const busy = { disabled: record.isPending, reason: "Saving…" };
  const act = (row: RequestRow, kind: string) => record.mutate({ kind, request_id: row.id });
  const error = query.error || record.error;
  return (
    <section className="letter-section" aria-label="Requests in this letter">
      <header className="letter-section-head">
        <h2>Requests in this letter</h2>
        <span className="ps-count num">{requests.length}</span>
        <span className="letter-fill" />
        <Button icon={<PlusOutlined />} onClick={() => setEditing("new")}>Add request</Button>
      </header>
      {error && <Alert type="error" showIcon title={error.message} />}
      {requests.length > 0 ? (
        <table className="letter-table">
          <colgroup><col /><col className="lc-date" /><col className="lc-state" /><col className="lc-reply" /><col className="lc-more" /></colgroup>
          <thead>
            <tr>
              <th>What is asked for</th><th>Deadline</th><th>State</th><th className="lc-reply">Reply</th>
              <th><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {requests.map((row) => {
              const state = requestState(row, today());
              const last = activity.filter((a) => a.request_id === row.id && ["acknowledgment", "response"].includes(a.kind)).at(-1);
              return (
                <tr key={row.id}>
                  <td>
                    <div className="letter-strong">{row.subject}</div>
                    <div className="letter-note">{askedLine(row)} · asked {formatDate(row.asked_on)} · {row.actor}</div>
                  </td>
                  <td className="num">
                    {row.deadline ? formatDate(row.deadline) : <span className="muted">No deadline</span>}
                    {row.deadline_source && <div className="letter-note">{row.deadline_source}</div>}
                  </td>
                  <td><StatusChip tone={state.tone}>{state.text}</StatusChip></td>
                  <td className="lc-reply">
                    {last?.source
                      ? <><ActivitySource code={code} source={last.source} /><div className="letter-note">{last.label}</div></>
                      : <span className="muted">{last ? `${last.label}, ${formatDate(last.created_at)}` : "No reply yet"}</span>}
                  </td>
                  <td>
                    <MoreMenu label={`Actions for ${row.subject}`} items={[
                      { key: "link", label: "Link a reply…", icon: <LinkOutlined />, onSelect: () => onLink("response", row.id) },
                      { key: "ack", label: "Link an acknowledgment…", icon: <LinkOutlined />, onSelect: () => onLink("acknowledgment", row.id) },
                      { key: "copy", label: "Link this letter's sent copy…", icon: <LinkOutlined />, onSelect: () => onLink("dispatch", row.id) },
                      { type: "divider" },
                      { key: "change", label: "Change…", icon: <EditOutlined />, onSelect: () => setEditing(row) },
                      ...(row.status === "open"
                        ? [{ key: "partial", label: "Record partial response", icon: <HistoryOutlined />, ...busy, onSelect: () => act(row, "partial") }]
                        : []),
                      row.status === "closed"
                        ? { key: "reopen", label: "Reopen", icon: <RollbackOutlined />, ...busy, onSelect: () => act(row, "reopen") }
                        : { key: "close", label: "Close request", icon: <CheckOutlined />, ...busy, onSelect: () => act(row, "close") },
                      ...(row.status !== "closed"
                        ? [{ key: "mistake", label: "Not a request", icon: <CloseOutlined />, ...busy, onSelect: () => act(row, "not_request") }]
                        : []),
                    ]} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : query.isSuccess && (
        <p className="letter-note">None yet. Add what the letter asks for to follow its deadline and replies.</p>
      )}
      <RequestForm open={!!editing} title={open ? "Change the request" : "Add a request"} request={open}
        start={open ? undefined : { asked_by: sent ? "you" : undefined }}
        pending={create.isPending || change.isPending} error={create.error ?? change.error}
        onSave={(values, done) => open ? change.mutate({ id: open.id, values }, { onSuccess: done }) : create.mutate(values, { onSuccess: done })}
        onClose={() => { create.reset(); change.reset(); setEditing(undefined); }} />
    </section>
  );
}
