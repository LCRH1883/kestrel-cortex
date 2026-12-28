import { FileTextOutlined, MailOutlined, PaperClipOutlined, SendOutlined } from "@caseorg/ui/icons";
import { useLayoutEffect, useRef } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { PanelTab, SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { MoveToCase } from "../correspondence/MoveToCase";
import { FlagBadges } from "../evidence/FlagBadges";
import { kindLabel } from "../evidence/kinds";
import { eitherCase, type SuggestedCases } from "./caseHintWords";
import { InboxLetterPane } from "./InboxLetterPane";
import { InboxReadingPane } from "./InboxReadingPane";
import { approvedCodes, inProceeding, subjectOf } from "./rowLinks";
import type { InboxRow } from "./types";
import "./inboxForms.css";
import "./inboxMailWorkspace.css";

const shortMailDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

/** The open email or letter, for reading: in the details panel, or above the list. */
export function MailReader({ open }: { open?: InboxRow }) {
  const pane = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
  }, [open?.id]);
  return (
    <section ref={pane} className="inbox-mail-reader" aria-label="Reading pane" tabIndex={0}>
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
}

/** A whole message in one cell, for a narrow list. */
export function InboxMailRow({ row, selected, suggested }: { row: InboxRow; selected: boolean; suggested?: SuggestedCases | null }) {
  const sender = row.sender_name || row.sender_address || row.received_from || "Unknown sender";
  const subject = subjectOf(row);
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
          {day && date && <time className="num" dateTime={date} title={formatDateTime(date)}>{shortMailDate.format(new Date(date))}</time>}
        </span>
        <span className="inbox-mail-row-line">
          <span className="cell-ellipsis" title={subject}>{subject}</span>
          {row.has_attachments && <PaperClipOutlined aria-label="Has attachments" />}
        </span>
        {suggested && <span className="inbox-mail-row-line" title={suggested.why}>
          <span className="cell-ellipsis">Suggested: {eitherCase(suggested.codes)}</span>
        </span>}
      </span>
    </button>
  );
}

function MessageFacts({ row, outlookFolder }: { row: InboxRow; outlookFolder?: string }) {
  const code = approvedCodes(row)[0]?.code;
  return (
    <div className="inbox-panel">
      <ItemHead
        label={code ? <RefLink className="id" to={inProceeding(code, row)} title={`Open ${row.label} in ${code}`}>{row.label}</RefLink>
          : <span className="mono">{row.label}</span>}
        meta={<>{kindLabel(row.kind)}{row.is_synthetic && " · synthetic"}</>}
        title={subjectOf(row)}
        status={!!row.flags.length && <FlagBadges flags={row.flags} />}
      />
      <div className="inbox-panel-part">
        <PropertyList>
          <Prop label="From">{row.sender_name || row.sender_address || row.received_from || null}
            {row.sender_name && row.sender_address && <div className="muted">{row.sender_address}</div>}</Prop>
          {row.sent_at && <Prop label="Sent">{formatDateTime(row.sent_at)}</Prop>}
          {outlookFolder && <Prop label="Folder">{outlookFolder}</Prop>}
          <Prop label="File name">{row.original_filename}</Prop>
          <Prop label="Added">{formatDateTime(row.created_at)}</Prop>
        </PropertyList>
      </div>
    </div>
  );
}

export function inboxMailSidebar({ open, bulk, selectedRows, outlookFolder, reader, onDone }: {
  open?: InboxRow;
  bulk: boolean;
  selectedRows: InboxRow[];
  outlookFolder?: string;
  /** The message is read in this panel, not above the list. */
  reader: boolean;
  /** Clears the ticked messages after filing them. */
  onDone: () => void;
}): SidePanel {
  if (bulk || !open) return {
    label: "Message details",
    title: "Selected messages",
    content: (
      <div className="inbox-panel">
        <ItemHead title={`${selectedRows.length} messages selected`} meta={selectedRows.map((row) => row.label).join(", ")} />
        <section className="inbox-panel-part"><h3>Where do these belong?</h3><MoveToCase rows={selectedRows} onDone={onDone} /></section>
      </div>
    ),
  };
  const filing = <><h3>Where does this belong?</h3><MoveToCase key={open.id} rows={[open]} /></>;
  const tabs: PanelTab[] = [
    reader
      ? { key: "message", label: "Message", children: (
          <div className="inbox-mail-panel"><MailReader open={open} /><section className="inbox-mail-filing">{filing}</section></div>
        ) }
      : { key: "file", label: "File in a case", children: (
          <div className="inbox-panel inbox-panel--plain"><section className="inbox-panel-part">{filing}</section></div>
        ) },
    { key: "details", label: "Details", children: <MessageFacts row={open} outlookFolder={outlookFolder} /> },
  ];
  return { label: "Message details", tabs };
}
