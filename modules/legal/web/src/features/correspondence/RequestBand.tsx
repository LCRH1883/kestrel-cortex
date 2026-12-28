import { Alert, App, Button } from "antd";
import { CheckOutlined, CloseOutlined, EditOutlined, HistoryOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RequestMarks } from "./RequestMarks";
import { recordActivity, today } from "./requestsApi";
import { askedLine, requestMarks, type RequestRow } from "./requestWords";

/** Between an open email's header and its text: each request on it that still waits, and how to settle it. */
export function RequestBand({ code, rows, error, onRetry, onAnswer, onChange }: {
  code: string;
  rows: RequestRow[];
  error?: Error | null;
  onRetry: () => void;
  onAnswer: (row: RequestRow) => void;
  onChange: (row: RequestRow) => void;
}) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const record = useMutation({
    mutationFn: ({ row, kind }: { row: RequestRow; kind: string }) => recordActivity(code, row.origin_id, { kind, request_id: row.id }),
    onSuccess: (_, { row, kind }) => {
      void client.invalidateQueries({ queryKey: ["correspondence-requests", code] });
      const key = `request-${row.id}`;
      if (kind === "not_request") {
        message.success({ key, duration: 10, content: <>No longer marked as a request.{" "}
          <Button type="link" size="small" onClick={() => { message.destroy(key); record.mutate({ row, kind: "reopen" }); }}>Undo</Button></> });
      } else message.success({ key, content: kind === "partial" ? "Marked as answered in part" : "The request is open again" });
    },
    onError: (e: Error) => message.error(e.message),
  });
  if (error) {
    return <div className="request-band"><Alert type="error" showIcon title="Requests could not be loaded."
      action={<Button size="small" onClick={onRetry}>Retry</Button>} /></div>;
  }
  if (!rows.length) return null;
  const busy = { disabled: record.isPending, reason: "Saving…" };
  return (
    <section className="request-band" aria-label="Open requests in this email">
      <ul>
        {rows.map((row) => (
          <li key={row.id}>
            <div className="request-band-text">
              <RequestMarks marks={requestMarks([row], today())} />
              <div className="letter-strong">{row.subject}</div>
              <div className="letter-note">
                {[askedLine(row), row.deadline && `reply by ${formatDate(row.deadline)} (${row.deadline_source})`,
                  row.status === "partial" && "answered in part"].filter(Boolean).join(" · ")}
              </div>
            </div>
            <Button icon={<CheckOutlined aria-hidden />} aria-label={`Answered: ${row.subject}`} onClick={() => onAnswer(row)}>Answered</Button>
            <MoreMenu label={`More for ${row.subject}`} items={[
              ...(row.status === "open"
                ? [{ key: "partial", label: "Answered in part", icon: <HistoryOutlined />, ...busy, onSelect: () => record.mutate({ row, kind: "partial" }) }]
                : []),
              { key: "change", label: "Change…", icon: <EditOutlined />, onSelect: () => onChange(row) },
              { key: "not", label: "Not a request", icon: <CloseOutlined />, ...busy, onSelect: () => record.mutate({ row, kind: "not_request" }) },
            ]} />
          </li>
        ))}
      </ul>
    </section>
  );
}
