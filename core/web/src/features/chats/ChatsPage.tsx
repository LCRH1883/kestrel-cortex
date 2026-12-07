import { useQueryClient } from "@tanstack/react-query";
import { ColumnWidthOutlined } from "@ant-design/icons";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { chatKeys, useChatDetail, useChatSources, type ChatRef } from "./api";
import { coverage, localTime, PlatformMark, plural, StatusMark } from "./format";
import { useChatNotes, type NoteChat, type SeqRange } from "./notes/api";
import { MessageNotes } from "./notes/MessageNotes";
import { NoteDialogs, type NoteDialog } from "./notes/NoteDialogs";
import { extendRange, inRange, messageLine, messageMenuItems, RangeBar, seqRange, type MsgRange } from "./notes/messageMenu";
import { MessagePanel } from "./MessagePanel";
import { MessageTimeline } from "./MessageTimeline";
import { SettingsPanel } from "./SettingsPanel";
import { SourcePanel } from "./SourcePanel";
import { FindSection, SourceList } from "./SourceList";
import type { ChatMessage } from "./types";
import "./chats.css";

const int = (s: string | null) => (s && /^\d+$/.test(s) ? Number(s) : undefined);

/**
 * Chats workspace (C1, one chat at a time): chat exports + find (left), the messages in export
 * order (centre), message / source / settings (right). All position is URL state:
 * /c/:code/chats/:label?v=&msg=&gen=&q=&sender=, so Back/Forward and search hits work.
 */
export function ChatsPage() {
  const { code = "", label = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const client = useQueryClient();

  const v = int(params.get("v"));
  const gen = int(params.get("gen"));
  const msg = int(params.get("msg"));
  const q = params.get("q") ?? "";
  const sender = params.get("sender") ?? "";
  const chat: ChatRef = { code, label, v, gen };

  const sources = useChatSources(code);
  const detail = useChatDetail(chat);
  const d = detail.data;
  const generation = gen ?? d?.parse?.generation;
  const [tab, setTab] = useState(msg != null ? "message" : "source");
  const timelineKey = `${label}|${v ?? ""}|${generation ?? ""}|${q}|${sender}`;
  // The selected message as the centre loaded it, tagged with the timeline it came from.
  const [loaded, setLoaded] = useState<{ key: string; m?: ChatMessage }>();
  const onMessage = useCallback((m?: ChatMessage) => setLoaded({ key: timelineKey, m }), [timelineKey]);
  const selected = loaded?.key === timelineKey && loaded.m?.seq === msg ? loaded.m : undefined;
  const { message } = AntApp.useApp();

  // Notes, evidence links and the run of messages being selected (reset with the timeline).
  const noteChat = useMemo<NoteChat | null>(
    () => (d && generation != null ? { code, label: d.label, version: d.version, generation } : null),
    [code, d?.label, d?.version, generation], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const notes = useChatNotes(noteChat);
  const [range, setRange] = useState<MsgRange | null>(null);
  useEffect(() => setRange(null), [timelineKey]);
  const [dialog, setDialog] = useState<NoteDialog>(null);
  const [original, setOriginal] = useState<{ seq: number; n: number }>();
  const rowsRef = useRef<ChatMessage[]>([]);
  const textOf = (r: SeqRange) =>
    rowsRef.current
      .filter((m) => m.seq >= r.from && m.seq <= r.to)
      .map((m) => messageLine(m, localTime(m)))
      .join("\n");
  const copy = (text: string, what: string) =>
    navigator.clipboard.writeText(text).then(
      () => message.success(`${what} copied`),
      () => message.error(`Could not copy the ${what.toLowerCase()}`),
    );
  const openDialog = (kind: "note" | "evidence", r: SeqRange) =>
    noteChat && setDialog({ kind, target: { chat: noteChat, range: r, preview: textOf(r) } });

  /** Change query parameters; null removes one. Pushes a history entry unless `replace`. */
  const setQuery = useCallback(
    (patch: Record<string, string | number | null>, replace = false) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, val] of Object.entries(patch)) {
            if (val == null || val === "") next.delete(k);
            else next.set(k, String(val));
          }
          return next;
        },
        { replace },
      );
    },
    [setParams],
  );

  // A re-parse finished: refresh the list (counts, coverage, status). The centre reloads by generation.
  const wasPending = useRef(false);
  useEffect(() => {
    if (wasPending.current && d && !d.pending) client.invalidateQueries({ queryKey: chatKeys.list(code) });
    wasPending.current = !!d?.pending;
  }, [d, client, code]);

  const selectMessage = useCallback(
    (seq: number) => {
      setQuery({ msg: seq });
      setTab((t) => (t === "settings" ? t : "message"));
    },
    [setQuery],
  );

  const none = <p className="muted chat-side-pad">Select a chat on the left.</p>;
  const list = sources.data?.sources ?? [];
  const others = list.filter((s) => s.label !== label && s.status === "ready").slice(0, 3).map((s) => s.label);

  const menuFor = (m: ChatMessage) => {
    const target = inRange(range, label, m.seq) ? seqRange(range!) : { from: m.seq, to: m.seq };
    return messageMenuItems({
      target,
      canExtend: range?.chat === label,
      onNote: () => openDialog("note", target),
      onEvidence: () => openDialog("evidence", target),
      onStart: () => setRange({ chat: label, start: m.seq, end: m.seq }),
      onExtend: () => setRange((r) => extendRange(r, label, m.seq)),
      onCopyText: () => copy(textOf(target), "Text"),
      onCopyLink: () => copy(window.location.origin + chatUrl(code, label, { v: d?.version, msg: m.seq }), "Link"),
      open: m.sent_at
        ? {
            label: "Open in side-by-side timeline",
            onSelect: () => navigate(chatTimelineUrl(code, { sources: [label, ...others], msg: `0:${m.seq}` })),
          }
        : { label: "Open in side-by-side timeline", reason: "This message has no readable time" },
      onOriginal: () => {
        selectMessage(m.seq);
        setTab("message");
        setOriginal((o) => ({ seq: m.seq, n: (o?.n ?? 0) + 1 }));
      },
    });
  };
  // Side by side: the open chat, or else every Ready chat (at most four).
  const sideBySide = label ? [label] : list.filter((s) => s.status === "ready").slice(0, 4).map((s) => s.label);

  return (
    <Workspace
      id="chats"
      reveal={{ right: msg }}
      left={{
        label: "Chats",
        title: "Chats",
        extra: (
          <Button
            size="small"
            type="text"
            icon={<ColumnWidthOutlined />}
            disabled={!sideBySide.length}
            title="Several chats side by side in time order"
            onClick={() => navigate(chatTimelineUrl(code, { sources: sideBySide }))}
          >
            Side by side
          </Button>
        ),
        content: (
          <>
            <SourceList
              code={code}
              sources={list}
              loading={sources.isPending}
              error={sources.error?.message}
              selected={label || undefined}
              onSelect={(s) => navigate(chatUrl(code, s.label, { v: s.version }))}
              onSettings={(s) => {
                navigate(chatUrl(code, s.label, { v: s.version }));
                setTab("settings");
              }}
            />
            {label && d && (
              <FindSection
                q={q}
                sender={sender}
                participants={d.participants}
                onChange={(next) => setQuery(next)}
              />
            )}
          </>
        ),
      }}
      right={{
        label: "Message and chat details",
        activeTab: tab,
        onTabChange: setTab,
        tabs: [
          {
            key: "message",
            label: "Message",
            children: label ? (
              <MessagePanel
                chat={chat}
                detail={d}
                generation={generation}
                seq={msg}
                message={selected}
                originalSignal={original}
                notes={(m) =>
                  noteChat && (
                    <MessageNotes
                      chat={noteChat}
                      notes={notes}
                      seq={m.seq}
                      onAddNote={() => openDialog("note", { from: m.seq, to: m.seq })}
                      onAddEvidence={() => openDialog("evidence", { from: m.seq, to: m.seq })}
                    />
                  )
                }
              />
            ) : (
              none
            ),
          },
          {
            key: "source",
            label: "Source",
            children: d ? (
              <SourcePanel code={code} detail={d} gen={gen} onSender={(name) => setQuery({ sender: name })} />
            ) : (
              none
            ),
          },
          {
            key: "settings",
            label: "Settings",
            children: d ? <SettingsPanel key={`${d.label}:${d.version}`} chat={chat} detail={d} /> : none,
          },
        ],
      }}
    >
      {!label ? (
        <p className="muted chat-pad">
          {list.length
            ? `${plural(list.length, "chat")} in ${code}. Select one on the left.`
            : `No chats in ${code} yet. Import a WhatsApp or SMS export with Import → Chat export at the top.`}
        </p>
      ) : detail.isError ? (
        <Alert
          className="chat-pad"
          type="error"
          showIcon
          title={
            detail.error instanceof ApiError && detail.error.status === 404
              ? gen
                ? `Parse ${gen} of ${label} is not available. It may have failed or not finished.`
                : `${label} is not a chat in ${code}.`
              : detail.error.message
          }
        />
      ) : !d ? (
        <Skeleton active className="chat-pad" />
      ) : (
        <>
          <Toolbar>
            <h1 className="chat-title" title={d.title}>
              {d.title || d.item_title}
            </h1>
            <PlatformMark platform={d.platform} label={d.platform_label} />
            <RefLink to={evidenceUrl(code, d.label)} title="Open in the evidence register">
              <span className="id">{d.label}</span>
            </RefLink>
            <span className="muted num chat-small">
              {plural(d.message_count, "message")} · {coverage(d.coverage_start, d.coverage_end)}
            </span>
            {d.status !== "ready" && (
              <StatusMark status={d.status} label={d.pending ? "Reading a new parse" : d.status_label} running={d.pending} />
            )}
            <span className="muted chat-small" title="Times shown are the exporting device's clock">
              Times: {d.parse?.settings?.timezone ?? d.timezone}
              {d.timezone_confirmed ? "" : " (assumed)"}
            </span>
          </Toolbar>
          {gen != null && d.parse && !d.parse.current && (
            <Alert
              banner
              type="warning"
              title={
                <>
                  Showing an older parse (generation {gen}).{" "}
                  <RefLink to={chatUrl(code, d.label, { v: d.version, msg })}>Show the current parse</RefLink>
                </>
              }
            />
          )}
          {(q || sender) && (
            <div className="chat-filterbar">
              Showing only messages
              {sender && (
                <>
                  {" "}from <b>{sender}</b>
                </>
              )}
              {q && (
                <>
                  {" "}matching “<b>{q}</b>”
                </>
              )}
              .{" "}
              <Button type="link" size="small" onClick={() => setQuery({ q: "", sender: "" })}>
                Show all
              </Button>
            </div>
          )}
          {range && (
            <RangeBar
              chatName={d.label}
              range={seqRange(range)}
              onNote={() => openDialog("note", seqRange(range))}
              onEvidence={() => openDialog("evidence", seqRange(range))}
              onCopy={() => copy(textOf(seqRange(range)), "Text")}
              onClear={() => setRange(null)}
            />
          )}
          <MessageTimeline
            key={timelineKey}
            chat={chat}
            generation={generation}
            filter={{ q, sender }}
            msg={msg}
            onSelect={selectMessage}
            onMessage={onMessage}
            marks={notes.index}
            inRange={(seq) => inRange(range, label, seq)}
            onExtend={(seq) => setRange((r) => extendRange(r, label, seq, msg != null ? { chat: label, seq: msg } : undefined))}
            menuFor={menuFor}
            rowsRef={rowsRef}
          />
          <NoteDialogs dialog={dialog} onClose={() => setDialog(null)} />
        </>
      )}
    </Workspace>
  );
}
