import { ArrowRightOutlined, ColumnWidthOutlined, FileTextOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Space, Spin } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList, PanelSection } from "@caseorg/ui/shell/parts";
import { useChatMessage, useChatSources, useOriginalLines, type ChatRef } from "./api";
import { DIRECTION_LABEL, KindMarkers, localFull, plural, PRECISION_LABEL, TZ_LABEL, utc } from "./format";
import { atMessage, moveLines } from "./originalLines";
import type { ChatDetail, ChatMessage } from "./types";

/** Right panel, Message tab: every fact about one message and the exact lines it came from. */
export function MessagePanel({
  chat,
  detail,
  generation,
  message,
  seq,
  notes,
  originalSignal,
}: {
  chat: ChatRef;
  detail?: ChatDetail;
  generation: number | null | undefined;
  /** The message when the centre has it loaded; otherwise it is fetched by seq. */
  message?: ChatMessage;
  seq?: number;
  /** The notes and evidence section for this message. */
  notes?: (m: ChatMessage) => ReactNode;
  /** "Show in original" from a message's menu: opens the lines for that message. */
  originalSignal?: { seq: number; n: number };
}) {
  const navigate = useNavigate();
  const fetched = useChatMessage(chat, generation, seq, !message);
  const m = message ?? fetched.data ?? undefined;
  // This chat first, then other read chats, up to four columns.
  const others = (useChatSources(chat.code).data?.sources ?? [])
    .filter((s) => s.label !== chat.label && s.status === "ready")
    .slice(0, 3)
    .map((s) => s.label);

  if (seq == null) return <p className="muted chat-side-pad">Select a message.</p>;
  if (!m) {
    if (fetched.isPending && fetched.fetchStatus !== "idle") return <Spin className="chat-side-pad" />;
    if (fetched.isError) return <Alert className="chat-side-pad" type="error" showIcon title={fetched.error.message} />;
    return <p className="muted chat-side-pad">Message {seq} is not in this parse.</p>;
  }
  const zone = detail?.parse?.settings?.timezone ?? detail?.timezone;
  return (
    <>
      <MessageLead number={m.seq} of={detail?.message_count} body={m.body}>
        {m.sent_at && detail?.parse?.current && (
          <Button size="small" icon={<ColumnWidthOutlined />} title="This message with other chats beside it, in time order"
            onClick={() => navigate(chatTimelineUrl(chat.code, { sources: [chat.label, ...others], msg: `0:${m.seq}` }))}>
            Open in side-by-side timeline
          </Button>
        )}
      </MessageLead>
      <PanelSection title="Who and when">
        <PropertyList labelWidth={96}>
          <Prop label="From">
            {m.name || m.sender || <span className="muted">none</span>}
            {m.phone && <span className="muted"> · {m.phone}</span>}
            {m.name && m.name !== m.sender && <div className="muted chat-small">Written in the export as “{m.sender}”</div>}
          </Prop>
          <Prop label="Phone time">
            {localFull(m.sent_local) ?? <span className="muted">not read</span>}
            {zone && <span className="muted"> ({zone}{detail?.parse?.current && zone === detail.timezone && !detail.timezone_confirmed ? ", assumed" : ""})</span>}
          </Prop>
          <Prop label="World time">{utc(m.sent_at) ?? <span className="muted">not known</span>}</Prop>
          <Prop label="As written">
            <span className="mono">{m.sent_raw || "–"}</span>
          </Prop>
          <Prop label="Precise to">{PRECISION_LABEL[m.precision] ?? m.precision}</Prop>
          <Prop label="Clock change">
            <span className="chat-status">
              <span className={`dot ${m.tz_status === "ok" ? "m-ok" : m.tz_status === "unparsed" ? "m-err" : "m-warn"}`} aria-hidden />{" "}
              {TZ_LABEL[m.tz_status] ?? m.tz_status}
            </span>
          </Prop>
          <Prop label="Direction">{DIRECTION_LABEL[m.direction] ?? m.direction}</Prop>
          {m.reply_to_seq != null && <Prop label="Reply to">message {m.reply_to_seq}</Prop>}
          {(m.kind !== "text" || m.media.length > 0 || m.edited) && <Prop label="Kind"><KindMarkers m={m} /></Prop>}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Where it came from">
        <PropertyList labelWidth={96}>
          {detail && <Prop label="Chat">{detail.title} <span className="muted">{detail.platform_label}</span></Prop>}
          <Prop label="File"><RefLink className="id" to={evidenceUrl(chat.code, chat.label)}>{chat.label}</RefLink></Prop>
          <Prop label="Lines">
            <span className="num">{m.lines[0] === m.lines[1] ? m.lines[0] : `${m.lines[0]}–${m.lines[1]}`}</span>
          </Prop>
          <Prop label="Bytes">
            <span className="num">{m.bytes[0].toLocaleString()}–{m.bytes[1].toLocaleString()}</span>
            <span className="muted"> ({plural(m.bytes[1] - m.bytes[0], "byte")})</span>
          </Prop>
          <Prop label="sha256">
            <span className="mono chat-hash">{m.raw_sha256}</span>
          </Prop>
        </PropertyList>
        <OriginalView
          key={JSON.stringify([chat.code, chat.label, chat.v, chat.gen, m.seq])}
          chat={chat}
          lines={m.lines}
          openSignal={originalSignal?.seq === m.seq ? originalSignal.n : 0}
        />
      </PanelSection>
      {notes?.(m)}
    </>
  );
}

/** The top of the Message tab: which message, its words, and where else to open it. */
export function MessageLead({ number, of, from, body, children }: {
  number: number;
  /** How many messages the chat has. */
  of?: number;
  /** The chat, where several are on screen. */
  from?: string;
  body: string;
  children?: ReactNode;
}) {
  return (
    <div className="chat-lead">
      <h3>Message {number} <span className="muted num">{of != null ? `of ${of.toLocaleString()}` : from}</span></h3>
      {body && <blockquote dir="auto">{body}</blockquote>}
      {children}
    </div>
  );
}

/** "Show in original": the stored file's lines around the message, with its own lines marked. */
export function OriginalView({
  chat,
  lines,
  openSignal = 0,
}: {
  chat: ChatRef;
  lines: [number, number];
  /** Changes to a new non-zero value to open the lines (from a message's context menu). */
  openSignal?: number;
}) {
  const [first, last] = lines;
  const [open, setOpen] = useState(openSignal > 0);
  const [range, setRange] = useState(() => atMessage(first, last));
  useEffect(() => {
    if (openSignal > 0) {
      setRange(atMessage(first, last));
      setOpen(true);
    }
  }, [openSignal, first, last]);
  const { from, to, focus } = range;
  const original = useOriginalLines(chat, from, to, open);
  const target = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open && original.data) target.current?.scrollIntoView({ block: "nearest" });
  }, [open, original.data, range]);

  if (!open)
    return (
      <Button size="small" icon={<FileTextOutlined />} onClick={() => {
        setRange(atMessage(first, last));
        setOpen(true);
      }}>
        Show in original
      </Button>
    );
  const d = original.data;
  return (
    <div className="chat-orig">
      <Space size={4} wrap>
        <Button size="small" disabled={!d || from <= 1} onClick={() => d && setRange(moveLines(range, d.line_count, "earlier"))}>
          Earlier lines
        </Button>
        <Button size="small" disabled={!d || to >= d.line_count} onClick={() => d && setRange(moveLines(range, d.line_count, "later"))}>
          Later lines
        </Button>
        {focus !== first && (
          <Button size="small" onClick={() => setRange(atMessage(first, last))}>Back to message</Button>
        )}
        <Button size="small" type="text" onClick={() => setOpen(false)}>
          Hide
        </Button>
      </Space>
      {original.isError && <Alert type="error" showIcon title={original.error.message} />}
      {!d && original.isFetching && <Spin size="small" />}
      {d && (
        <>
          <p className="muted chat-orig-meta" role="status">
            Lines {from}–{Math.min(to, d.line_count)} of {d.line_count.toLocaleString()}
            {d.member_name ? ` in ${d.member_name}` : ""}
            {d.encoding ? ` · ${d.encoding}` : ""}. Exactly as stored.{" "}
            {first > to || last < from
              ? `The selected message starts on line ${first}.`
              : "The marked lines belong to this message."}
          </p>
          <div className="chat-orig-lines" role="table" aria-label="Original lines">
            {d.lines.map((ln) => {
              const mine = ln.no >= lines[0] && ln.no <= lines[1];
              return (
                <div
                  key={ln.no}
                  role="row"
                  ref={ln.no === focus ? target : undefined}
                  className={`chat-orig-line${mine ? " is-mine" : ""}`}
                  title={`Line ${ln.no}, bytes ${ln.bytes[0]}–${ln.bytes[1]}${mine ? " (this message)" : ""}`}
                >
                  <span role="cell" className="chat-orig-no">
                    {mine && <ArrowRightOutlined className="chat-orig-mark" aria-label="This message" />}
                    {ln.no}
                  </span>
                  <span role="cell" className="chat-orig-text">
                    {ln.text || " "}
                  </span>
                </div>
              );
            })}
          </div>
          <p className="muted chat-orig-meta">
            Original sha256 <span className="mono chat-hash">{d.original_sha256}</span>
            {d.member_name && d.member_sha256 && (
              <>
                <br />
                {d.member_name} sha256 <span className="mono chat-hash">{d.member_sha256}</span>
              </>
            )}
          </p>
        </>
      )}
    </div>
  );
}
