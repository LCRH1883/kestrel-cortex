import { CommentOutlined, EditOutlined, InboxOutlined, PaperClipOutlined, SendOutlined, SwapOutlined } from "@caseorg/ui/icons";
import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import type { CorrRow, CorrWay } from "./corrRows";
import type { useCorrRowMenu } from "./useCorrRowMenu";

const WAY_ICON: Record<CorrWay, ReactNode> = {
  draft: <EditOutlined aria-hidden />, outgoing: <SendOutlined aria-hidden />, incoming: <InboxOutlined aria-hidden />,
  internal: <SendOutlined aria-hidden />, between: <SwapOutlined aria-hidden />, "": null,
};

/** Draft, Sent or Received: a mark and the word. */
export function Way({ row, word = true }: { row: CorrRow; word?: boolean }) {
  return (
    <span className={`corr-way corr-way--${row.way || "none"}`} title={word ? undefined : row.wayText}>
      {WAY_ICON[row.way]}{word ? <span>{row.wayText}</span> : <span className="sr-only">{row.wayText}</span>}
    </span>
  );
}

export const rowDate = (r: CorrRow) => r.day ? formatDate(r.day) : r.way === "draft" ? "Not sent" : "No date";
export const rowName = (r: CorrRow) => [r.wayText, r.who, r.subject, rowDate(r), r.label].filter(Boolean).join(", ");

/** What else is worth knowing about a row: where a copy came from, and a file that was not read in full. */
export function RowMarks({ row }: { row: CorrRow }) {
  const m = row.kind === "message" ? row.message : undefined;
  if (!m) return null;
  return (
    <>
      {m.derived && <span className="chip chip--tag" title="Extracted from an archive or a parent message">Derived copy</span>}
      {m.parse_status && m.parse_status !== "parsed" && (
        <StatusChip tone={m.parse_status === "partial" ? "warn" : "bad"} title="How much of the message could be read">
          {{ partial: "Read in part", blocked: "Blocked", unsupported: "Not supported", failed: "Not read" }[m.parse_status]}
        </StatusChip>
      )}
    </>
  );
}

/** Everything in the case's correspondence, one row each, as wide as its place (counts and direction step aside). */
export function CorrTable({ code, rows, label, heading, onOpen, menu, empty, marks }: {
  code: string;
  rows: CorrRow[];
  /** Accessible name. */
  label: string;
  /** A column heading that sorts (useListTools). */
  heading: (key: string) => ReactNode;
  onOpen: (row: CorrRow) => void;
  menu: ReturnType<typeof useCorrRowMenu>;
  empty: ReactNode;
  /** More chips for a row, by its key. */
  marks?: (key: string) => ReactNode;
}) {
  const body = useRef<HTMLTableSectionElement>(null);
  function onKeyDown(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const buttons = [...(body.current?.querySelectorAll<HTMLElement>(".corr-open") ?? [])];
    if (!buttons.length) return;
    e.preventDefault();
    const at = buttons.findIndex((b) => b.closest("tr")?.contains(document.activeElement));
    buttons[at < 0 ? 0 : Math.min(buttons.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))].focus();
  }
  return (
    <div className="corr-table-wrap">
      {menu.menu}
      <table className="corr-table" aria-label={`${label}, ↑↓ to move`}>
        <colgroup>
          <col className="cc-way" /><col className="cc-who" /><col /><col className="cc-n" /><col className="cc-n" />
          <col className="cc-date" /><col className="cc-label" />
        </colgroup>
        <thead>
          <tr>
            <th className="cc-way">{heading("Direction")}</th>
            <th className="cc-who">{heading("From or to")}</th>
            <th>{heading("Subject")}</th>
            <th className="cc-n" title="Attachments"><PaperClipOutlined aria-hidden /><span className="sr-only">Attachments</span></th>
            <th className="cc-n" title="Messages in the thread"><CommentOutlined aria-hidden /><span className="sr-only">Messages in the thread</span></th>
            <th className="cc-date">{heading("Date")}</th>
            <th className="cc-label">{heading("Label")}</th>
          </tr>
        </thead>
        <tbody ref={body} onKeyDown={onKeyDown}>
          {rows.map((r, i) => (
            <tr key={r.key} {...menu.rowProps(r)} onClick={(e) => {
              if (!(e.target as HTMLElement).closest("a, button") && !window.getSelection()?.toString()) onOpen(r);
            }}>
              <td className="cc-way"><Way row={r} /></td>
              <td className="cc-who"><span className="corr-cut" title={r.who}>{r.who}</span></td>
              <td>
                <div className="corr-subject-cell">
                  <div className="corr-subject-text">
                    <button type="button" className="corr-open corr-cut" tabIndex={i === 0 ? 0 : -1} title={r.subject}
                      aria-label={r.kind === "attached" ? `Open ${r.subject} (${r.label})` : rowName(r)} onClick={() => onOpen(r)}>
                      {r.subject}
                    </button>
                    {r.kind === "attached" ? (
                      <span className="corr-second">
                        Attached to <RefLink to={correspondenceUrl(code, r.email.label)} title={r.email.subject}>{r.email.label}</RefLink>
                      </span>
                    ) : <span className="corr-second corr-cut" title={r.second || undefined}>
                      <span className="corr-narrow">{r.wayText} · {r.who}{r.second && " · "}</span>{r.second}
                    </span>}
                  </div>
                  <RowMarks row={r} />
                  {marks?.(r.key)}
                </div>
              </td>
              <td className="cc-n num">{r.attachments > 0 && <span title={`${r.attachments} attachment(s)`}><PaperClipOutlined aria-hidden /> {r.attachments}</span>}</td>
              <td className="cc-n num">{r.thread > 1 && <span title={`${r.thread} messages in this thread here`}><CommentOutlined aria-hidden /> {r.thread}</span>}</td>
              <td className="cc-date num" title={r.kind === "message" ? r.message.sent_at_raw || "No Date header" : undefined}>
                {r.day ? formatDate(r.day) : <span className="muted">{rowDate(r)}</span>}
              </td>
              <td className="cc-label">
                {r.label
                  ? <RefLink to={r.kind === "attached" ? evidenceUrl(code, r.label) : correspondenceUrl(code, r.label)}>{r.label}</RefLink>
                  : <span className="muted">No label</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && empty}
    </div>
  );
}
