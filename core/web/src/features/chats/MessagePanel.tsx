import { ColumnWidthOutlined, FileTextOutlined } from "@ant-design/icons";
import { Alert, Button, Space, Spin } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList, PanelSection } from "@caseorg/ui/shell/parts";
import { useChatMessage, useChatSources, useOriginalLines, type ChatRef } from "./api";
import { DIRECTION_LABEL, KindMarkers, localFull, plural, PRECISION_LABEL, TZ_LABEL, utc } from "./format";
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
      <PanelSection title="Message">
        <PropertyList labelWidth={96}>
          <Prop label="Number">
            <span className="num">{m.seq}</span>
            {detail && <span className="muted"> of {detail.message_count.toLocaleString()}</span>}
          </Prop>
          <Prop label="As written">
            <span className="mono">{m.sent_raw || "—"}</span>
          </Prop>
          <Prop label="Device time">
            {localFull(m.sent_local) ?? <span className="muted">not read</span>}
            {zone && <span className="muted"> ({zone}{detail?.parse?.current && zone === detail.timezone && !detail.timezone_confirmed ? ", assumed" : ""})</span>}
          </Prop>
          <Prop label="UTC">{utc(m.sent_at) ?? <span className="muted">not known</span>}</Prop>
          <Prop label="Precision">{PRECISION_LABEL[m.precision] ?? m.precision}</Prop>
          <Prop label="Clock change">
            <span className="chat-status">
              <span className={`dot ${m.tz_status === "ok" ? "m-ok" : m.tz_status === "unparsed" ? "m-err" : "m-warn"}`} aria-hidden />{" "}
              {TZ_LABEL[m.tz_status] ?? m.tz_status}
            </span>
          </Prop>
          <Prop label="Sender">
            {m.name || m.sender || <span className="muted">none</span>}
            {m.phone && <span className="muted"> · {m.phone}</span>}
            {m.name && m.name !== m.sender && <div className="muted chat-small">Written in the export as “{m.sender}”</div>}
          </Prop>
          <Prop label="Direction">{DIRECTION_LABEL[m.direction] ?? m.direction}</Prop>
          {m.reply_to_seq != null && <Prop label="Reply to">message {m.reply_to_seq}</Prop>}
          {(m.kind !== "text" || m.media.length > 0 || m.edited) && (
            <Prop label="Kind">
              <KindMarkers m={m} />
            </Prop>
          )}
        </PropertyList>
        {m.sent_at && detail?.parse?.current && (
          <RefLink
            to={chatTimelineUrl(chat.code, { sources: [chat.label, ...others], msg: `0:${m.seq}` })}
            title="This message with other chats beside it, in time order"
          >
            <ColumnWidthOutlined aria-hidden /> Open in side-by-side timeline
          </RefLink>
        )}
      </PanelSection>
      <PanelSection title="In the original">
        <PropertyList labelWidth={96}>
          <Prop label="Lines">
            <span className="num">
              {m.lines[0] === m.lines[1] ? m.lines[0] : `${m.lines[0]}–${m.lines[1]}`}
            </span>
          </Prop>
          <Prop label="Bytes">
            <span className="num">
              {m.bytes[0].toLocaleString()}–{m.bytes[1].toLocaleString()}
            </span>
            <span className="muted"> ({plural(m.bytes[1] - m.bytes[0], "byte")})</span>
          </Prop>
          <Prop label="sha256">
            <span className="mono chat-hash">{m.raw_sha256}</span>
          </Prop>
        </PropertyList>
        <OriginalView
          key={`${chat.label}:${chat.v}:${m.seq}`}
          chat={chat}
          lines={m.lines}
          openSignal={originalSignal?.seq === m.seq ? originalSignal.n : 0}
        />
      </PanelSection>
      {notes?.(m)}
    </>
  );
}

const CONTEXT = 4;
const STEP = 20;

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
  const [open, setOpen] = useState(openSignal > 0);
  useEffect(() => {
    if (openSignal > 0) setOpen(true);
  }, [openSignal]);
  const [before, setBefore] = useState(CONTEXT);
  const [after, setAfter] = useState(CONTEXT);
  const from = Math.max(1, lines[0] - before);
  // The server returns at most 400 lines per request.
  const to = Math.min(lines[1] + after, from + 399);
  const original = useOriginalLines(chat, from, to, open);
  const firstMarked = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (original.data) firstMarked.current?.scrollIntoView({ block: "nearest" });
  }, [original.data]);

  if (!open)
    return (
      <Button size="small" icon={<FileTextOutlined />} onClick={() => setOpen(true)}>
        Show in original
      </Button>
    );
  const d = original.data;
  return (
    <div className="chat-orig">
      <Space size={4} wrap>
        <Button size="small" disabled={from <= 1} onClick={() => setBefore((n) => n + STEP)}>
          Earlier lines
        </Button>
        <Button size="small" disabled={!!d && to >= d.line_count} onClick={() => setAfter((n) => n + STEP)}>
          Later lines
        </Button>
        <Button size="small" type="text" onClick={() => setOpen(false)}>
          Hide
        </Button>
      </Space>
      {original.isError && <Alert type="error" showIcon title={original.error.message} />}
      {!d && original.isFetching && <Spin size="small" />}
      {d && (
        <>
          <p className="muted chat-orig-meta">
            Lines {from}–{Math.min(to, d.line_count)} of {d.line_count.toLocaleString()}
            {d.member_name ? ` in ${d.member_name}` : ""}
            {d.encoding ? ` · ${d.encoding}` : ""}. Exactly as stored; the marked lines are this message.
          </p>
          <div className="chat-orig-lines" role="table" aria-label="Original lines">
            {d.lines.map((ln) => {
              const mine = ln.no >= lines[0] && ln.no <= lines[1];
              return (
                <div
                  key={ln.no}
                  role="row"
                  ref={ln.no === lines[0] ? firstMarked : undefined}
                  className={`chat-orig-line${mine ? " is-mine" : ""}`}
                  title={`Line ${ln.no}, bytes ${ln.bytes[0]}–${ln.bytes[1]}${mine ? " (this message)" : ""}`}
                >
                  <span role="cell" className="chat-orig-no">
                    {mine && <span className="chat-orig-mark" aria-label="This message">▸</span>}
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
