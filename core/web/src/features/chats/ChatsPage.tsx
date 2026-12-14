import { useCombinedSelection } from "./CombinedEvidence";
import { AcrossChats, acrossUrl } from "./AcrossChats";
import { PersonFilter, personKey, personNames, personOptions } from "./PersonFilter";
import { RecordLinks } from "../links/RecordLinks";
import { useMessageLinks } from "./MessageLinks";
import { senderKey, useFiledColours } from "./PeopleColours";
import { ReviewPane, ReviewList } from "./ReviewPane";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ColumnWidthOutlined } from "@ant-design/icons";
import { Alert, App as AntApp, Button, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import type { Anchor } from "@caseorg/viewers/pdf/types";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatTimelineUrl, chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { chatKeys, useChatDetail, useChatSources, type ChatRef } from "./api";
import { coverage, localTime, PlatformMark, plural, StatusMark } from "./format";
import { useChatNotes, type NoteChat, type SeqRange } from "./notes/api";
import { MessageNotes } from "./notes/MessageNotes";
import { NoteDialogs, type NoteDialog, type NoteKind } from "./notes/NoteDialogs";
import { extendRange, inRange, messageLine, messageMenuItems, RangeBar, seqRange, type MsgRange } from "./notes/messageMenu";
import { CourtMarkDialogs, useChatMarks, type CourtDialog } from "./marks/CourtMarks";
import { ExhibitPdfModal } from "./exhibits/ExhibitPdfModal";
import type { ExhibitTarget } from "./exhibits/exhibit";
import { markedCount, withCourtMarks } from "./marks/marks";
import { useChatLanguages } from "./languages/api";
import { filterOptions, filterWords } from "./languages/words";
import { useChatMedia } from "./media/api";
import { MediaPanel } from "./media/MediaPanel";
import { MessagePanel } from "./MessagePanel";
import { MessageTimeline } from "./MessageTimeline";
import { SettingsPanel } from "./SettingsPanel";
import { SourcePanel } from "./SourcePanel";
import { FindSection, SourceList } from "./SourceList";
import { TranscriptHits } from "./transcripts/TranscriptHits";
import { useTranslationLayer } from "./translations/api";
import { MessageTranslation } from "./translations/MessageTranslation";
import { TranslationPanel } from "./translations/TranslationPanel";
import type { ChatMessage } from "./types";
import "./chats.css";

const int = (s: string | null) => (s && /^\d+$/.test(s) ? Number(s) : undefined);

/**
 * Chats workspace (C1, one chat at a time): chat exports + find (left), the messages in export
 * order (centre), message / source / settings (right). All position is URL state:
 * /c/:code/chats/:label?v=&msg=&gen=&q=&sender=&lang=, so Back/Forward and search hits work. ?anchor= (a cited
 * passage, e.g. from an evidence use or a chronology account) opens its parse with its messages selected.
 */
export function ChatsPage({ restrictedLabel = "Restricted" }: { restrictedLabel?: string } = {}) {
  const { code = "", label = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  // Selecting the same chat or transcript again should still uncover the messages on a phone.
  // Keep this key across filter changes so the search results stay available in the sidebar.
  const visit = location.state?.chatVisit;
  const client = useQueryClient();

  const collection = useCombinedSelection(code);
  const across = !label && params.has("across");
  const review = !label && !across && (int(params.get("review")) || "new");
  const v = int(params.get("v"));
  const gen = int(params.get("gen"));
  const msg = int(params.get("msg"));
  const q = params.get("q") ?? "";
  const person = params.get("person") ?? "";
  const peopleKeys = person ? person.split(",") : [];
  const sender = params.get("sender") ?? "";
  const lang = params.get("lang") ?? ""; // the language filter: a code, "mul" or "unknown"
  const route = { code, label, v, gen };
  const detail = useChatDetail(route);
  const d = detail.data;
  const generation = gen ?? d?.parse?.generation;
  const chat: ChatRef = { ...route, v: d?.version ?? v, gen: generation ?? undefined };
  const filedColours = useFiledColours(route, d);
  const choices = useMemo(() => personOptions((d?.participants ?? []).map(p => {
    const style = filedColours.styles.get(senderKey(p.name, p.phone));
    return { id: p.id, name: p.name, count: p.message_count, owner: p.is_self, detail: p.phone || p.handle, style, party: style?.partyId };
  })), [d?.participants, filedColours.styles]);
  // ?tl=: the translation layer shown under the messages.
  const tl = int(params.get("tl"));
  const layer = useTranslationLayer(chat, tl);

  const sources = useChatSources(code);
  const media = useChatMedia(chat, !!label, generation);
  const [tab, setTab] = useState(msg != null ? "message" : "source");
  const languages = useChatLanguages(chat, !!label);
  const timelineKey = `${code}|${label}|${chat.v ?? ""}|${generation ?? ""}|${q}|${sender}|${person}|${lang}`;
  // The selected message as the centre loaded it, tagged with the timeline it came from.
  const [loaded, setLoaded] = useState<{ key: string; m?: ChatMessage }>();
  const onMessage = useCallback((m?: ChatMessage) => setLoaded({ key: timelineKey, m }), [timelineKey]);
  const selected = loaded?.key === timelineKey && loaded.m?.seq === msg ? loaded.m : undefined;
  const { message, modal } = AntApp.useApp();

  // Notes, evidence links and the run of messages being selected (reset with the timeline).
  const noteChat = useMemo<NoteChat | null>(
    () => (d && generation != null ? { code, label: d.label, version: d.version, generation } : null),
    [code, d?.label, d?.version, generation], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const notes = useChatNotes(noteChat);
  const messageLinks = useMessageLinks(noteChat, notes);
  // Runs of messages marked not for court: the tag on each message, and the two menu actions.
  const courtMarks = useChatMarks(noteChat);
  const markIndex = useMemo(() => withCourtMarks(notes.index, courtMarks), [notes.index, courtMarks]);
  const [courtDialog, setCourtDialog] = useState<CourtDialog>(null);
  const [exhibit, setExhibit] = useState<ExhibitTarget | null>(null);
  const court = (r: SeqRange) =>
    noteChat
      ? {
          marked: markedCount(courtMarks, r),
          onMark: () => setCourtDialog({ kind: "mark", chat: noteChat, range: r }),
          onRemove: () => setCourtDialog({ kind: "unmark", chat: noteChat, range: r, data: courtMarks }),
        }
      : undefined;
  const [range, setRange] = useState<MsgRange | null>(null);
  useEffect(() => setRange(null), [timelineKey]);

  // A cited passage: open the parse it was cited in, scroll to its first message and select its messages.
  const anchorId = int(params.get("anchor"));
  const cited = useQuery({
    queryKey: ["anchor", code, anchorId],
    queryFn: () => api<Anchor>(`proceedings/${code}/anchors/${anchorId}`),
    enabled: anchorId != null,
  });
  useEffect(() => {
    const a = cited.data;
    if (!a || !d || a.label !== label || generation == null) return;
    const seqs = a.segments.map((s) => /^m(\d+)$/.exec(s.block_key ?? "")?.[1]).filter(Boolean).map(Number);
    if (!seqs.length) return;
    if (a.run && a.run.generation !== generation) return setQuery({ gen: a.run.generation }, { replace: true });
    const from = Math.min(...seqs);
    setRange({ chat: label, start: from, end: Math.max(...seqs) });
    setQuery({ anchor: null, msg: from }, { replace: true });
    setTab("message");
  }, [cited.data, label, generation, timelineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const [dialog, setDialog] = useState<NoteDialog>(null);
  const [original, setOriginal] = useState<{ seq: number; n: number }>();
  const rowsRef = useRef<ChatMessage[]>([]);
  const readRange = async (r: SeqRange) => {
    if (!noteChat || r.to - r.from >= 500) throw new Error("Choose up to 500 messages.");
    const { version, generation } = noteChat;
    const size = r.to - r.from + 1;
    const page = await api<{ generation: number; messages: ChatMessage[] }>(
      `proceedings/${code}/chats/${encodeURIComponent(label)}/messages?v=${version}&gen=${generation}&after=${r.from - 1}&limit=${size}`,
    );
    if (page.generation !== generation || page.messages.length !== size || page.messages.some((m, i) => m.seq !== r.from + i))
      throw new Error("Could not read the entire selection.");
    const loaded = new Set(rowsRef.current.map(m => m.seq));
    const hidden = page.messages.filter(m => !loaded.has(m.seq)).length;
    if (hidden) {
      const proceed = await modal.confirm({
        title: `The selection includes ${plural(hidden, "message")} outside the loaded results`,
        content: <div className="quote chat-note-quote">{textOf(page.messages)}</div>,
        okText: `Use all ${size} messages`,
      });
      if (!proceed) return null;
    }
    return page.messages;
  };
  const textOf = (rows: ChatMessage[]) => rows
      .map((m) => messageLine(m, localTime(m)))
      .join("\n");
  const copy = (text: string, what: string) =>
    navigator.clipboard.writeText(text).then(
      () => message.success(`${what} copied`),
      () => message.error(`Could not copy the ${what.toLowerCase()}`),
    );
  const copyRange = (r: SeqRange) => readRange(r).then(rows => { if (rows) copy(textOf(rows), "Text"); }).catch(e => message.error(e.message));
  const openDialog = async (kind: NoteKind, r: SeqRange) => {
    if (!noteChat) return;
    const rows = await readRange(r).catch(e => { message.error(e.message); return null; });
    if (!rows) return;
    setDialog({
      kind,
      target: {
        chat: noteChat,
        range: r,
        preview: textOf(rows),
        title: d?.title,
        timezone: d?.parse?.settings?.timezone ?? d?.timezone,
        first: rows.find((m) => m.seq >= r.from && m.seq <= r.to && m.sent_local),
      },
    });
  };

  /** Change query parameters; null removes one. Pushes a history entry unless `replace`. */
  const setQuery = useCallback(
    (patch: Record<string, string | number | null>, options?: { replace?: boolean; panel?: "centre" | "right" }) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, val] of Object.entries(patch)) {
            if (val == null || val === "") next.delete(k);
            else next.set(k, String(val));
          }
          return next;
        },
        {
          replace: options?.replace,
          state: { chatVisit: options?.panel === "centre" ? location.key : visit, chatDetails: options?.panel === "right" },
        },
      );
    },
    [setParams, location.key, visit],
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
    const key = senderKey(m.sender, m.phone);
    const participant = d?.participants.find(p => p.name === m.sender && p.phone === m.phone);
    return [
      { key: "file", label: "Add to evidence", onSelect: () => d && setExhibit({
        kind: "run", chat: { label: d.label, version: d.version, title: d.title }, generation, ...target,
      }) },
      ...(participant && m.kind !== "system" ? [{
        key: "across", label: "Find this person across chats",
        onSelect: () => navigate(acrossUrl(code, [personKey(participant.id, filedColours.styles.get(key)?.partyId)])),
      }, {
        key: "filter-person", label: "Filter by this person",
        onSelect: () => setQuery({ person: personKey(participant.id, filedColours.styles.get(key)?.partyId),
          sender: "", msg: null, q: "" }, { panel: "centre" }),
      }] : []),
      ...(d?.parse?.current && filedColours.styles.has(key) && m.kind !== "system"
        ? [{ key: "person", label: "Link as a person", onSelect: () => filedColours.openLink(key) }] : []),
      ...messageMenuItems({
      target,
      canExtend: range?.chat === label,
      onNote: () => openDialog("note", target),
      onTag: () => openDialog("tag", target),
      onEvidence: () => openDialog("evidence", target),
      onEvent: () => openDialog("event", target),
      court: court(target),
      onStart: () => setRange({ chat: label, start: m.seq, end: m.seq }),
      onExtend: () => setRange((r) => extendRange(r, label, m.seq)),
      onCopyText: () => copyRange(target),
      onCopyLink: () => copy(window.location.origin + chatUrl(code, label, { v: d?.version, gen: chat.gen, msg: m.seq }), "Link"),
      open: m.sent_at && d?.parse?.current
        ? {
            label: "Open in side-by-side timeline",
            onSelect: () => navigate(chatTimelineUrl(code, { sources: [label, ...others], msg: `0:${m.seq}` })),
          }
        : { label: "Open in side-by-side timeline", reason: m.sent_at ? "The timeline uses the current reading" : "This message has no readable time" },
      onOriginal: () => {
        setQuery({ msg: m.seq }, { panel: "right" });
        setTab("message");
        setOriginal((o) => ({ seq: m.seq, n: (o?.n ?? 0) + 1 }));
      },
    })];
  };
  // Side by side: the open chat, or else every Ready chat (at most four).
  const sideBySide = label ? [label] : list.filter((s) => s.status === "ready").slice(0, 4).map((s) => s.label);

  return (
    <Workspace
      id="chats"
      reveal={{
        inlineRight: msg,
        right: location.state?.chatDetails && location.key,
        centre: across ? "across" : review ? String(review) : label ? [code, label, v, gen, msg, visit].join("|") : "",
      }}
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
            <ReviewList code={code} selected={review} />
            <SourceList
              code={code}
              sources={list}
              loading={sources.isPending}
              error={sources.error?.message}
              selected={label || undefined}
              onSelect={(s) => navigate(chatUrl(code, s.label, { v: s.version }), { state: { chatVisit: location.key } })}
              onSettings={(s) => {
                navigate(chatUrl(code, s.label, { v: s.version }), { state: { chatDetails: true } });
                setTab("settings");
              }}
            />
            {label && d && (
              <FindSection
                key={label}
                q={q}
                sender={sender || person}
                language={lang}
                languages={filterOptions(languages.data)}
                personFilter={<PersonFilter options={choices} value={peopleKeys}
                  legacySender={sender} onChange={keys => setQuery({ person: keys.join(","), sender: "", msg: null }, { panel: "centre" })} />}
                onChange={(next) => setQuery(next.sender === "" ? { ...next, person: "" } : next)}
              >
                {(searched) => (
                  <TranscriptHits chat={chat} q={searched} selected={msg} onJump={(seq) => {
                    setQuery({ q: "", sender: "", person: "", lang: "", msg: seq }, { panel: "centre" });
                    setTab("message");
                  }} />
                )}
              </FindSection>
            )}
          </>
        ),
      }}
      right={review ? undefined : {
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
                notes={(m) => (
                  <>
                    {layer && <MessageTranslation chat={chat} layer={layer} m={m} />}
                    {noteChat && (
                      <MessageNotes
                        chat={noteChat}
                        notes={notes}
                        seq={m.seq}
                        onAddNote={() => openDialog("note", { from: m.seq, to: m.seq })}
                        onAddTag={() => openDialog("tag", { from: m.seq, to: m.seq })}
                        onAddEvidence={() => openDialog("evidence", { from: m.seq, to: m.seq })}
                        onAddEvent={() => openDialog("event", { from: m.seq, to: m.seq })}
                      />
                    )}
                  </>
                )}
              />
            ) : (
              none
            ),
          },
          {
            key: "source",
            label: "Source",
            children: d ? (
              <SourcePanel code={code} detail={d} onSender={(name) => setQuery({ sender: name, person: "" })} />
            ) : (
              none
            ),
          },
          {
            key: "media",
            label: "Media",
            children: d ? <MediaPanel chat={chat} media={media.data} error={media.error} /> : none,
          },
          {
            key: "settings",
            label: "Settings",
            children: d ? <SettingsPanel key={`${d.label}:${d.version}:${d.profile_key}:${d.self_name}`} chat={route} detail={d} /> : none,
          },
          {
            key: "translation",
            label: "Translation",
            children: d ? (
              <TranslationPanel chat={chat} platform={d.platform} layerId={tl} onLayer={(id) => setQuery({ tl: id }, { replace: true })} range={range ? seqRange(range) : undefined} />
            ) : (
              none
            ),
          },
        ],
      }}
    >
      {across ? <AcrossChats key={code} code={code} people={peopleKeys} selection={collection} /> : review ? (
        <ReviewPane key={code + ":" + review + ":" + location.key} code={code} id={review} restrictedLabel={restrictedLabel} />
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
            {filedColours.control}
            <PlatformMark platform={d.platform} label={d.platform_label} />
            <RecordLinks code={code} source={`chat:${d.label}`} />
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
              {d.parse?.current && d.timezone === d.parse.settings?.timezone && !d.timezone_confirmed && " (assumed)"}
            </span>
          </Toolbar>
          {gen != null && d.parse && !d.parse.current && (
            <Alert
              banner
              type="warning"
              title={
                <>
                  Showing an older parse (generation {gen}).{" "}
                  <RefLink to={chatUrl(code, d.label, { v: d.version })}>Show the current parse</RefLink>
                </>
              }
            />
          )}
          {(q || sender || person || lang) && (
            <div className="chat-filterbar">
              Showing only messages
              {person && <> from <b>{personNames(choices, peopleKeys)}</b>
                <Button type="link" size="small" onClick={() => navigate(acrossUrl(code, peopleKeys))}>
                  Find across chats
                </Button></>}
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
              {lang && <> {filterWords(lang)}</>}.{" "}
              <Button type="link" size="small" onClick={() => setQuery({ q: "", sender: "", person: "", lang: "" })}>
                Show all
              </Button>
            </div>
          )}
          {range && (
            <RangeBar
              chatName={d.label}
              range={seqRange(range)}
              onNote={() => openDialog("note", seqRange(range))}
              onTag={() => openDialog("tag", seqRange(range))}
              onEvidence={() => openDialog("evidence", seqRange(range))}
              onEvent={() => openDialog("event", seqRange(range))}
              onCourt={court(seqRange(range))?.onMark}
              onExhibit={() =>
                setExhibit({ kind: "run", chat: { label: d.label, version: d.version, title: d.title }, generation, ...seqRange(range) })
              }
              onCopy={() => copyRange(seqRange(range))}
              onClear={() => setRange(null)}
            />
          )}
          <MessageTimeline
            key={timelineKey}
            messageLinks={messageLinks}
            senderStyles={filedColours.styles}
            chat={chat}
            generation={generation}
            filter={{ q, sender, person, language: lang }}
            msg={msg}
            onSelect={selectMessage}
            onMessage={onMessage}
            marks={markIndex}
            inRange={(seq) => inRange(range, label, seq)}
            onExtend={(seq) => setRange((r) => extendRange(r, label, seq, msg != null ? { chat: label, seq: msg } : undefined))}
            menuFor={menuFor}
            rowsRef={rowsRef}
            translation={layer}
            media={media.bySeq}
            partOf={media.data?.part_of}
          />
          <NoteDialogs dialog={dialog} onClose={() => setDialog(null)} />
          <CourtMarkDialogs dialog={courtDialog} onClose={() => setCourtDialog(null)} />
          {exhibit && (
            <ExhibitPdfModal code={code} target={exhibit} layers={tl != null ? { [exhibit.kind === "run" ? exhibit.chat.label : ""]: tl } : undefined} onClose={() => setExhibit(null)} />
          )}
        </>
      )}
    </Workspace>
  );
}
