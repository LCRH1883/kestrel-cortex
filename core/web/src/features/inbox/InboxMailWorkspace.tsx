import { FileTextOutlined, MailOutlined, PaperClipOutlined, SendOutlined } from "@ant-design/icons";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { MoveToCase } from "../correspondence/MoveToCase";
import { FlagBadges } from "../evidence/FlagBadges";
import { kindLabel } from "../evidence/kinds";
import { InboxLetterPane } from "./InboxLetterPane";
import { InboxReadingPane } from "./InboxReadingPane";
import type { InboxReaderLayout } from "./inboxReaderLayout";
import type { InboxRow } from "./types";
import "./inboxMailWorkspace.css";

const shortMailDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: "UTC" });

export function InboxMailWorkspace({ layout, list, open }: {
  layout: InboxReaderLayout;
  list: ReactNode;
  open?: InboxRow;
}) {
  const readerRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (readerRef.current) readerRef.current.scrollTop = 0;
  }, [open?.id]);

  const messages = <section key="messages" className="inbox-mail-list" aria-label="Message list">{list}</section>;
  const reader = (
    <section key="reader" ref={readerRef} className="inbox-mail-reader" aria-label="Reading pane" tabIndex={0}>
      {open ? (
        open.kind === "email" ? <InboxReadingPane key={open.id} acquisitionId={open.id} /> : <InboxLetterPane key={open.id} row={open} />
      ) : (
        <div className="inbox-mail-empty">
          <MailOutlined aria-hidden />
          <span>Select an email or letter to read it.</span>
        </div>
      )}
    </section>
  );
  return (
    <div className="inbox-mail-centre">
      <div className="inbox-mail-layout" data-reader-layout={layout}>
        {layout === "above" ? [reader, messages] : [messages, reader]}
      </div>
    </div>
  );
}

export function InboxMailRow({ row, selected }: { row: InboxRow; selected: boolean }) {
  const sender = row.sender_name || row.sender_address || row.received_from || "Unknown sender";
  const subject = row.title || row.original_filename || "(No subject)";
  const date = row.sent_at || (row.kind !== "email" ? row.created_at : undefined);
  const day = formatDate(date);
  return (
    <button type="button" className="inbox-mail-row" aria-current={selected || undefined}>
      <span className="inbox-mail-avatar" aria-hidden>
        {row.kind !== "email" ? <FileTextOutlined /> : row.direction === "outgoing" ? <SendOutlined /> : <MailOutlined />}
      </span>
      <span className="inbox-mail-row-text">
        <span className="inbox-mail-row-line">
          <strong className="cell-ellipsis" title={sender}>{row.direction === "outgoing" ? `Sent · ${sender}` : sender}</strong>
          {day && <time className="num" dateTime={date} title={formatDateTime(date)}>{shortMailDate.format(new Date(day))}</time>}
        </span>
        <span className="inbox-mail-row-line">
          <span className="cell-ellipsis" title={subject}>{subject}</span>
          {row.has_attachments && <PaperClipOutlined aria-label="Has attachments" />}
        </span>
      </span>
    </button>
  );
}

export function inboxMailSidebar({ open, bulk, selectedRows, outlookFolder, onDone }: {
  open?: InboxRow;
  bulk: boolean;
  selectedRows: InboxRow[];
  outlookFolder?: string;
  onDone: () => void;
}): SidePanel {
  return {
    label: "Message details",
    title: "Message details",
    content: bulk ? (
      <PanelSection title="Move to case" count={selectedRows.length}>
        <p className="note inbox-mail-selected">{selectedRows.map((row) => row.label).join(", ")}</p>
        <MoveToCase rows={selectedRows} onDone={onDone} />
      </PanelSection>
    ) : open ? (
      <>
        <div className="inbox-mail-details item-head">
          <div className="inbox-mail-details-sender">
            <span className="inbox-mail-avatar" aria-hidden>{open.kind === "email" ? <MailOutlined /> : <FileTextOutlined />}</span>
            <strong>{open.sender_name || open.sender_address || open.received_from || kindLabel(open.kind)}</strong>
            {open.sender_address && open.sender_name && <div className="muted">{open.sender_address}</div>}
          </div>
          <PropertyList labelWidth={48}>
            <Prop label="Label"><span className="mono">{open.label}</span></Prop>
            <Prop label="Type">{kindLabel(open.kind)}{open.is_synthetic && <span className="muted"> · synthetic</span>}</Prop>
            {open.sent_at && <Prop label="Sent">{formatDateTime(open.sent_at)}</Prop>}
            {outlookFolder && <Prop label="Folder">{outlookFolder}</Prop>}
          </PropertyList>
          {!!open.flags.length && <FlagBadges flags={open.flags} />}
        </div>
        <PanelSection title="Move to case"><MoveToCase key={open.id} rows={[open]} /></PanelSection>
      </>
    ) : (
      <div className="empty-line">Select a message to see its details or tick several to move them together.</div>
    ),
  };
}
