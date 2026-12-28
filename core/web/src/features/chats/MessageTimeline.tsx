import { chatUrl } from "@caseorg/ui/links/urls";
import { ScissorOutlined } from "@caseorg/ui/icons";
import { MessageLinks, type MessageIndex } from "./MessageLinks";
import { senderKey, type Appearance } from "./PeopleColours";
import { messageSide } from "./messageSide";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Alert, Spin, Tooltip } from "antd";
import { memo, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type MutableRefObject } from "react";
import { ContextMenu, type ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useChatMessages, type ChatRef, type MessageFilter } from "./api";
import { dayLabel, KindMarkers, localDay, localFull, localTime, plural, TZ_LABEL, utc } from "./format";
import type { SeqMarks } from "./notes/api";
import { MessageMedia } from "./media/MessageMedia";
import type { MessageMediaEntry, MessageMediaMap } from "./media/words";
import { NoteMarks, senderTitle } from "./notes/messageMenu";
import { languageMark } from "./languages/words";
import { useTranslations, type TranslationLayer, type TranslationRow } from "./translations/api";
import { TranslationText } from "./translations/MessageTranslation";
import type { ChatMessage } from "./types";

const EDGE = 36; // room above and below the rows for "start of the export" / "loading" lines

/**
 * One chat export in export order (seq), virtualised, loading keyset pages in both directions.
 * Opens around `msg` when given, scrolls to it and highlights it. Remount (key) to change source,
 * parse or filter.
 */
export function MessageTimeline({
  messageLinks,
  senderStyles,
  chat,
  generation,
  filter,
  msg,
  onSelect,
  onMessage,
  marks,
  inRange,
  onExtend,
  menuFor,
  rowsRef,
  translation,
  media,
  partOf,
}: {
  messageLinks?: MessageIndex;
  senderStyles?: Map<string, Appearance>;
  chat: ChatRef;
  generation: number | null | undefined;
  filter: MessageFilter;
  msg?: number;
  onSelect: (seq: number) => void;
  /** Hands the selected message up (when it is loaded) so the side panel needs no request. */
  onMessage?: (m: ChatMessage | undefined) => void;
  /** Notes and evidence uses per seq, for the markers. */
  marks?: Map<number, SeqMarks>;
  /** Whether a message is in the run being selected. */
  inRange?: (seq: number) => boolean;
  /** Shift+click: extend the run to this message. */
  onExtend?: (seq: number) => void;
  /** The context menu of a message. */
  menuFor?: (m: ChatMessage) => ContextMenuItem[];
  /** Receives the loaded messages, for copying and previews. */
  rowsRef?: MutableRefObject<ChatMessage[]>;
  /** The translation layer shown under each message, when one is chosen. */
  translation?: TranslationLayer;
  /** The export's files per message, shown under it. */
  media?: MessageMediaMap;
  /** The chat's evidence label, for "part of EV-… (chat)". */
  partOf?: { label: string };
}) {
  // Where the loaded window is centred. Only changes when ?msg= points outside what is loaded.
  const [anchor, setAnchor] = useState(msg);
  const query = useChatMessages(chat, generation, filter, anchor);
  const rows = useMemo(() => query.data?.pages.flatMap((p) => p.messages) ?? [], [query.data]);
  const indexOf = useMemo(() => new Map(rows.map((r, i) => [r.seq, i])), [rows]);
  const total = query.data?.pages[0]?.total;
  if (rowsRef) rowsRef.current = rows;

  const scrollRef = useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 82,
    overscan: 12,
    paddingStart: EDGE,
    paddingEnd: EDGE,
    getItemKey: (i) => rows[i]?.seq ?? i,
    // Keep the message at the top of the view in place when earlier pages are put in front.
    anchorTo: "end",
  });

  // ?msg= outside the loaded window (search hit, Back, a link): load the window around it.
  useEffect(() => {
    if (msg != null && msg !== anchor && !indexOf.has(msg) && !query.isPending) setAnchor(msg);
  }, [msg, anchor, indexOf, query.isPending]);

  const selectedRow = msg != null ? rows[indexOf.get(msg) ?? -1] : undefined;
  useEffect(() => onMessage?.(selectedRow), [selectedRow, onMessage]);

  // Bring the selected message into view (centred when it is off screen). A click skips this.
  const scrolledTo = useRef<number | undefined>(undefined);
  const clicked = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (msg == null || scrolledTo.current === msg) return;
    const idx = indexOf.get(msg);
    if (idx == null) return;
    scrolledTo.current = msg;
    if (clicked.current === msg) return;
    const range = virtualizer.range;
    const inView = range && idx > range.startIndex && idx < range.endIndex;
    virtualizer.scrollToIndex(idx, { align: inView ? "auto" : "center" });
  }, [msg, indexOf, virtualizer]);

  // Load more when the view nears either end. One request at a time (a second would cancel the first).
  const items = virtualizer.getVirtualItems();
  const firstIndex = items[0]?.index;
  const lastIndex = items[items.length - 1]?.index;
  const translations = useTranslations(chat, translation, translation ? items.map((i) => rows[i.index]?.seq).filter((s) => s != null) : []);
  const { hasPreviousPage, hasNextPage, isFetching, fetchPreviousPage, fetchNextPage } = query;
  const settled = msg == null || scrolledTo.current === msg || !indexOf.has(msg);
  useEffect(() => {
    if (isFetching || firstIndex == null || lastIndex == null || !settled) return;
    if (firstIndex <= 4 && hasPreviousPage) fetchPreviousPage();
    else if (lastIndex >= rows.length - 5 && hasNextPage) fetchNextPage();
  }, [firstIndex, lastIndex, rows.length, isFetching, hasPreviousPage, hasNextPage, fetchPreviousPage, fetchNextPage, settled]);

  const select = useCallback(
    (seq: number, e?: MouseEvent) => {
      if (e?.shiftKey && onExtend) {
        window.getSelection()?.removeAllRanges();
        onExtend(seq);
        return;
      }
      // Selecting text to copy it is not a click on the row.
      if (e && window.getSelection()?.toString()) return;
      clicked.current = seq;
      onSelect(seq);
    },
    [onSelect, onExtend],
  );

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!rows.length) return;
    const cur = msg != null ? (indexOf.get(msg) ?? -1) : -1;
    const next = Math.min(rows.length - 1, Math.max(0, cur + (e.key === "ArrowDown" ? 1 : -1)));
    const seq = rows[next].seq;
    clicked.current = seq;
    onSelect(seq);
    virtualizer.scrollToIndex(next, { align: "auto" });
    requestAnimationFrame(() =>
      scrollRef.current?.querySelector<HTMLElement>(`[data-seq="${seq}"]`)?.focus({ preventScroll: true }),
    );
  };

  if (generation == null) return <p className="muted chat-pad">This chat has not been read yet. Its messages appear here once it is.</p>;
  if (query.isError) return <Alert className="chat-pad" type="error" showIcon title={query.error.message} />;
  if (query.isPending) return <Spin className="chat-pad" />;
  if (!rows.length)
    return (
      <p className="muted chat-pad">
        {filter.q || filter.sender || filter.person || filter.language ? "No messages match the search or filter." : "This parse found no messages."}
      </p>
    );

  const selectedIndex = msg != null ? indexOf.get(msg) : undefined;
  const focusIndex = selectedIndex ?? firstIndex ?? 0;
  const size = virtualizer.getTotalSize();

  return (
    <div
      ref={scrollRef}
      className="chat-scroll"
      role="list"
      aria-label={`Messages${total != null ? `, ${plural(total, "message")}` : ""}, ↑↓ to move`}
      onKeyDown={onKeyDown}
    >
      <div className="chat-canvas" style={{ height: size }}>
        <div className="chat-edge" style={{ top: 0 }}>
          {query.isFetchingPreviousPage
            ? "Loading earlier messages…"
            : hasPreviousPage
              ? "Earlier messages load as you scroll"
              : filter.q || filter.sender || filter.person || filter.language
                ? "First matching message"
                : "Start of the export"}
        </div>
        {items.map((item) => {
          const m = rows[item.index];
          const day = localDay(m.sent_local);
          const prevDay = item.index > 0 ? localDay(rows[item.index - 1].sent_local) : null;
          return (
            <div
              key={item.key}
              data-index={item.index}
              ref={virtualizer.measureElement}
              className="chat-vrow"
              style={{ transform: `translateY(${item.start}px)` }}
            >
              {day && day !== prevDay && (
                <div className="chat-day" role="separator">
                  <span>{dayLabel(day)}</span>
                </div>
              )}
              <MessageRow
                links={messageLinks?.get(m.seq)}
                appearance={senderStyles?.get(senderKey(m.sender, m.phone))}
                m={m}
                selected={m.seq === msg}
                focusable={item.index === focusIndex}
                onSelect={select}
                marks={marks?.get(m.seq)}
                ranged={inRange?.(m.seq) ?? false}
                menu={menuFor}
                layer={translation}
                translated={translations.get(m.seq)}
                chat={chat}
                media={media?.get(m.seq)}
                partOf={partOf}
              />
            </div>
          );
        })}
        <div className="chat-edge" style={{ top: size - EDGE }}>
          {query.isFetchingNextPage
            ? "Loading later messages…"
            : hasNextPage
              ? "Later messages load as you scroll"
              : filter.q || filter.sender || filter.person || filter.language
                ? "Last matching message"
                : "End of the export"}
        </div>
      </div>
    </div>
  );
}

const MessageRow = memo(function MessageRow({
  links,
  appearance,
  m,
  selected,
  focusable,
  onSelect,
  marks,
  ranged,
  menu,
  layer,
  translated,
  chat,
  media,
  partOf,
}: {
  links?: ReturnType<MessageIndex["get"]>;
  appearance?: Appearance;
  m: ChatMessage;
  selected: boolean;
  focusable: boolean;
  onSelect: (seq: number, e?: MouseEvent) => void;
  marks?: SeqMarks;
  ranged: boolean;
  menu?: (m: ChatMessage) => ContextMenuItem[];
  layer?: TranslationLayer;
  translated?: TranslationRow;
  chat: ChatRef;
  media?: MessageMediaEntry;
  partOf?: { label: string };
}) {
  const time = localTime(m);
  const flagged = m.tz_status !== "ok";
  const language = languageMark(m.languages);
  const row = (
    <div
      role="listitem"
      data-side={messageSide(m, appearance?.owner)}
      className={`chat-msg chat-kind-${m.kind}${ranged ? " chat-in-range" : ""}${m.scope ? " chat-out-of-scope" : ""}`}
      data-seq={m.seq}
      aria-current={selected ? "true" : undefined}
      tabIndex={focusable ? 0 : -1}
      onClick={(e) => onSelect(m.seq, e)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect(m.seq);
        }
      }}
    >
      <div className="chat-head">
        <span className="chat-sender" title={senderTitle(m)}>
          {m.name || m.sender || <span className="muted">{m.kind === "system" ? "System" : "No sender"}</span>}
        </span>
        <Tooltip
          placement="top"
          mouseEnterDelay={0.4}
          title={
            <div className="chat-tip">
              <div>Device time: {localFull(m.sent_local) ?? "not read"}</div>
              <div>UTC: {utc(m.sent_at) ?? "not known"}</div>
              <div>As written: “{m.sent_raw}”</div>
              {flagged && <div>{TZ_LABEL[m.tz_status]}</div>}
            </div>
          }
        >
          <span className="chat-time num">
            {time ?? <span className="muted">{m.sent_raw || "no time"}</span>}
            {flagged && (
              <span className="dot m-warn chat-time-flag" role="img" aria-label={TZ_LABEL[m.tz_status]} />
            )}
          </span>
        </Tooltip>
        <KindMarkers m={m} part="state" />
        <MessageLinks code={chat.code} seq={m.seq} style={appearance} links={links} />
      </div>
      <div className="chat-body">
        <div className="chat-bubble" data-colour={m.kind !== "system" ? appearance?.colour : undefined}>
          {m.reply_to_seq != null && <span className="muted chat-small chat-reply">Reply to message {m.reply_to_seq}</span>}
          {m.body && <div className="chat-text">{m.body}</div>}
          {layer && translated && (
            <TranslationText layer={layer} row={translated} original={chatUrl(chat.code, chat.label, { v: chat.v, msg: m.seq })} />
          )}
          <KindMarkers m={m} part="content" />
          <MessageMedia chat={chat} entry={media} note={m.media_note} partOf={partOf} />
        </div>
        {language && (
          <span className="chat-markers chat-language" title="The language found by the detector on this computer">
            {language}
          </span>
        )}
        <NoteMarks marks={marks} />
        {m.scope && (
          <span className="muted chat-small chat-scope-tag" title="Out of the case scope: kept out of search and AI; nothing is deleted">
            <ScissorOutlined aria-hidden /> Out of scope · {m.scope.status === "excluded" ? "Excluded" : "Not included"}
            {m.scope.name ? ` · ${m.scope.name}` : ""}
          </span>
        )}
        {ranged && <span className="chat-sr">In the selected run of messages</span>}
      </div>
    </div>
  );
  if (!menu) return row;
  return (
    <ContextMenu className="chat-msg-menu" label={`Actions for message ${m.seq}`} items={() => menu(m)}>
      {row}
    </ContextMenu>
  );
});
